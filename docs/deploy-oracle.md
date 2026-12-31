# Деплой на Oracle Cloud (Always Free)

Итог: сайт работает по HTTPS на твоём домене, база PostGIS хранится на сервере,
сертификат выпускается и продлевается автоматически (Caddy).

Что понадобится: аккаунт Oracle Cloud, SSH-клиент (в Windows уже есть `ssh`
в PowerShell) и домен — подойдёт бесплатный DuckDNS.

> Бесплатные лимиты Oracle меняются. Перед созданием сервера сверься со страницей
> [Always Free Resources](https://docs.oracle.com/en-us/iaas/Content/FreeTier/resourceref.htm).

## 1. Сервер

1. Зарегистрируйся на [cloud.oracle.com](https://cloud.oracle.com). Регион выбирается
   один раз, сменить его потом нельзя.
2. **Compute → Instances → Create instance.**
   - Image: **Ubuntu 24.04** (aarch64).
   - Shape: **Ampere → VM.Standard.A1.Flex**, 1–2 OCPU и 6–12 GB памяти.
     Проекту хватит и 1 OCPU / 6 GB.
   - Networking: оставь «Assign a public IPv4 address».
   - SSH keys: «Generate a key pair» и скачай приватный ключ.
3. Если пишет *Out of capacity* — попробуй другой Availability Domain или позже.
4. Запиши **Public IP** сервера.

## 2. Открыть порты 80 и 443

**В Oracle Cloud:** Instance → Subnet → Security List → **Add Ingress Rules**:

| Source CIDR | Protocol | Destination port |
|---|---|---|
| `0.0.0.0/0` | TCP | `80` |
| `0.0.0.0/0` | TCP | `443` |
| `0.0.0.0/0` | UDP | `443` |

**На самом сервере** образы Ubuntu от Oracle закрывают порты в iptables — открой их
(шаг 4, после подключения по SSH):

```bash
sudo iptables -I INPUT 6 -m state --state NEW -p tcp --dport 80 -j ACCEPT
sudo iptables -I INPUT 6 -m state --state NEW -p tcp --dport 443 -j ACCEPT
sudo iptables -I INPUT 6 -p udp --dport 443 -j ACCEPT
sudo netfilter-persistent save
```

## 3. Домен

Вариант без затрат — [DuckDNS](https://www.duckdns.org): войди, создай поддомен,
например `roadpriority`, и укажи в нём Public IP сервера. Получится
`roadpriority.duckdns.org`.

Есть свой домен — создай A-запись на IP сервера.

## 4. Docker и проект

```powershell
# Windows PowerShell, путь к скачанному ключу свой
ssh -i C:\Users\me\Downloads\ssh-key.key ubuntu@<PUBLIC_IP>
```

```bash
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker $USER
exit   # перезайди по SSH, чтобы группа docker применилась
```

```bash
git clone https://github.com/mansur2286969sgma/roadmap.git
cd roadmap
cp .env.production.example .env
openssl rand -hex 24   # дважды: для DB_PASSWORD и для ADMIN_TOKEN
nano .env              # DOMAIN, DB_PASSWORD, ADMIN_TOKEN, ROBOFLOW_API_KEY, GEMINI_API_KEY
docker compose -f compose.prod.yaml up -d --build
```

Первая сборка на ARM занимает несколько минут. Потом открой `https://<DOMAIN>`.
Сертификат Caddy получает сам, если домен уже указывает на сервер и порты открыты.

## 5. Как работает публичная версия

- Посетители смотрят карту, аналитику, считают планы и отправляют сообщения.
- **Статусы и общие веса** меняются только с `ADMIN_TOKEN`: открой карточку дефекта,
  нажми «Обновить» — сайт попросит токен и запомнит его в этом браузере.
- **ИИ-сканер:** не больше `DETECT_LIMIT_PER_HOUR` распознаваний в час с одного IP,
  сообщения — не больше `REPORT_LIMIT_PER_HOUR`. Ключ Roboflow хранится только в
  `.env` на сервере, браузер его не видит.

## 6. Обслуживание

```bash
cd ~/roadmap
git pull && docker compose -f compose.prod.yaml up -d --build      # обновить
docker compose -f compose.prod.yaml restart caddy                   # если менялся deploy/Caddyfile
docker compose -f compose.prod.yaml logs -f app                     # логи
```

### Резервные копии

Сервис `backup` раз в сутки складывает базу и фото в `~/roadmap/backups` и хранит последние 7 копий
(`BACKUP_KEEP` в `.env`). На самом сервере они спасают от ошибки, но не от потери сервера, поэтому иногда
скачивай копию себе: двойной клик по `scripts/download-backup.cmd`. Она появится в папке `roadmap-backups`
рядом с проектом. Ключ `roadmap-ssh-key*.key` скрипт ищет там же.

```bash
docker compose -f compose.prod.yaml exec backup sh /backup.sh once  # копия прямо сейчас
```

Восстановить копию, на этом же сервере или на новом (файл сначала положи в `~/roadmap/backups`):

```bash
docker compose -f compose.prod.yaml stop app
docker compose -f compose.prod.yaml exec backup sh /backup.sh restore road-2026-12-31-173150.tar.gz
docker compose -f compose.prod.yaml start app
```

Копия сначала разворачивается в отдельную базу. Если файл повреждён, текущие данные остаются на месте.

Oracle может забрать бесплатный сервер, если он долго простаивает. Условия описаны
на странице Always Free Resources. Поэтому копия на своём компьютере обязательна.
