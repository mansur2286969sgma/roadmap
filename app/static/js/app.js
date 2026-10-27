"use strict";
const $ = (selector) => document.querySelector(selector);
const $$ = (selector) => [...document.querySelectorAll(selector)];
const types = {pothole:"Яма",bump:"Кочка",manhole:"Просевший люк",marking:"Повреждённая разметка"};
const statuses = {new:"Новый",confirmed:"Подтверждён",in_progress:"В работе",fixed:"Устранён"};
const roads = {local:"Местная дорога",main:"Основная дорога",arterial:"Магистральная дорога"};
const factors = {severity:"Серьёзность",confirmations:"Подтверждения",road_class:"Класс дороги",age:"Давность"};
const factorHints = {severity:"Оценка повреждения от 1 до 5",confirmations:"Логарифм числа сообщений, до 100",road_class:"Значимость дороги для города",age:"Рост с насыщением, масштаб — 30 дней"};
const nextStatus = {new:"confirmed",confirmed:"in_progress",in_progress:"fixed"};
const number = new Intl.NumberFormat("ru-RU",{maximumFractionDigits:0});
const decimal = new Intl.NumberFormat("ru-RU",{minimumFractionDigits:2,maximumFractionDigits:2});
const money = (n) => `${number.format(n)} ₸`;
const score = (n) => decimal.format(n);
const escapeHtml = (s) => String(s).replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const level = (n) => n >= .65 ? "high" : n >= .4 ? "medium" : "low";
const badge = (d) => `<span class="score-badge ${level(d.priority)}">${score(d.priority)}</span>`;
const locationText = (d) => `${d.lat.toFixed(5)}, ${d.lon.toFixed(5)}`;
let defects = [], currentWeights = {}, map, reportMap, markerLayer, reportMarker;
let mapKind = "", dataVersion = 0, weightsDirty = false, activeView = "map";

async function api(path, options = {}) {
  let response;
  try { response = await fetch(path,{...options,headers:{"Content-Type":"application/json",...options.headers}}); }
  catch { throw new Error("Нет связи с сервером. Проверьте, запущен ли Docker, и обновите страницу."); }
  const body = await response.json().catch(()=>({}));
  if (!response.ok) {
    const detail = body.detail;
    throw new Error(typeof detail === "string" ? detail : Array.isArray(detail)
      ? "Проверьте введённые значения. Координаты, серьёзность и бюджет должны быть в допустимых пределах."
      : "Не удалось выполнить запрос. Попробуйте ещё раз.");
  }
  return body;
}
function notice(message, success = false) {
  const el = $("#notice"); el.textContent = message; el.hidden = false;
  el.classList.toggle("success",success);
}
async function busy(form, action) {
  const button = form.querySelector('[type="submit"]');
  if (button.disabled) return;
  button.disabled = true; button.setAttribute("aria-busy","true");
  try { await action(); } catch(error) { notice(error.message); }
  finally { button.disabled = false; button.removeAttribute("aria-busy"); }
}
function showView(name) {
  if (!$("#view-"+name)) name = "map";
  activeView = name;
  $$(".view").forEach(el=>el.classList.toggle("active",el.id==="view-"+name));
  $$(".nav-item").forEach(el=>{el.classList.toggle("active",el.dataset.view===name);el.setAttribute("aria-current",el.dataset.view===name?"page":"false");});
  $("#crumb").textContent = {map:"Карта города",report:"Сообщить о дефекте",priorities:"Приоритеты",planner:"Планировщик бюджета"}[name];
  if (location.hash !== "#"+name) history.replaceState(null,"","#"+name);
  if (name === "map" && map) requestAnimationFrame(()=>map.invalidateSize());
  if (name === "report") initReportMap();
}
function initMap(config) {
  if (!window.L) { notice("Не удалось загрузить библиотеку карты. Таблица и планировщик доступны."); return; }
  map = L.map("map",{zoomControl:false}).setView([config.lat,config.lon],13);
  L.control.zoom({position:"bottomright"}).addTo(map);
  const tiles = addTiles(map);
  tiles.on("tileerror",()=>{$("#tile-warning").hidden=false;});
  markerLayer = L.layerGroup().addTo(map);
}
function addTiles(target) {
  return L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png",{
    maxZoom:19,attribution:'&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a> contributors'
  }).addTo(target);
}
function initReportMap() {
  if (!window.L || !map) return;
  if (!reportMap) {
    reportMap = L.map("report-map").setView(map.getCenter(),14); addTiles(reportMap);
    reportMap.on("click",event=>{
      $("#report-lat").value=event.latlng.lat.toFixed(6); $("#report-lon").value=event.latlng.lng.toFixed(6);
      updateReportMarker();
    });
  }
  requestAnimationFrame(()=>reportMap.invalidateSize());
}
function updateReportMarker() {
  if (!reportMap) return;
  const lat=Number($("#report-lat").value),lon=Number($("#report-lon").value);
  if (!$("#report-lat").value || !$("#report-lon").value || Math.abs(lat)>90 || Math.abs(lon)>180) return;
  if (reportMarker) reportMarker.setLatLng([lat,lon]);
  else reportMarker=L.marker([lat,lon],{icon:L.divIcon({className:"report-pin",iconSize:[18,18],iconAnchor:[9,9]})}).addTo(reportMap);
}
function drawMap() {
  const visible=defects.filter(d=>(!mapKind||d.defect_type===mapKind)&&(!$("#map-status").value||d.status===$("#map-status").value));
  $("#map-count").textContent=`${number.format(visible.length)} дефектов на карте`;
  if (!markerLayer) return;
  markerLayer.clearLayers();
  // Low priorities are drawn first, keeping urgent defects visible above them.
  [...visible].reverse().forEach(d=>{
    const color=d.status==="fixed"?"#9aab98":{high:"#ca6651",medium:"#d6a052",low:"#52866a"}[level(d.priority)];
    const marker=L.circleMarker([d.lat,d.lon],{radius:d.priority>=.65?7:5.5,color:"#fff",weight:1.8,fillColor:color,fillOpacity:d.status==="fixed"?.45:.95}).addTo(markerLayer);
    const popup=document.createElement("div");
    popup.innerHTML=`<div class="popup-header"><strong>${types[d.defect_type]} #${d.id}</strong>${badge(d)}</div><div class="popup-subtitle">${roads[d.road_class]} · ${statuses[d.status]}</div>${Object.entries(d.explanation).map(([key,p])=>`<div class="popup-factor"><span>${factors[key]}</span><strong>+${score(p.contribution)}</strong></div>`).join("")}<button class="popup-button">Объяснение и статус →</button>`;
    popup.querySelector("button").addEventListener("click",()=>openDefect(d.id));
    marker.bindPopup(popup).bindTooltip(`${types[d.defect_type]} #${d.id} · ${score(d.priority)}`);
  });
}
function drawTable() {
  const visible=defects.filter(d=>(!$("#table-kind").value||d.defect_type===$("#table-kind").value)&&(!$("#table-status").value||d.status===$("#table-status").value));
  $("#table-count").textContent=visible.length;
  $("#priority-table").innerHTML=visible.length?visible.map(d=>`<tr><td><strong>${types[d.defect_type]} <span class="muted">#${d.id}</span></strong><small>${locationText(d)} · ${roads[d.road_class]}</small></td><td>${badge(d)}</td><td><span class="severity-dots" aria-label="${d.max_severity} из 5">${"●".repeat(d.max_severity)}<span style="color:#e0e6d9">${"●".repeat(5-d.max_severity)}</span></span></td><td>${d.confirmations_count}</td><td>${money(d.estimated_cost)}</td><td><span class="status-badge ${d.status}">${statuses[d.status]}</span></td><td><button class="row-detail" data-defect="${d.id}" aria-label="Открыть дефект ${d.id}">↗</button></td></tr>`).join(""):'<tr><td colspan="7" class="empty">По выбранным фильтрам дефектов нет.</td></tr>';
}
async function refresh() {
  const [stats,items]=await Promise.all([api("/stats"),api("/defects")]);
  defects=items;
  $("#stat-reports").textContent=number.format(stats.reports_count);
  $("#stat-defects").textContent=number.format(stats.defects_count);
  $("#stat-high").textContent=defects.filter(d=>d.priority>=.65&&d.status!=="fixed").length;
  $("#stat-fixed").textContent=stats.by_status.fixed||0;
  $("#stat-fixed-share").textContent=stats.defects_count?`${Math.round((stats.by_status.fixed||0)/stats.defects_count*100)}% от всех дефектов`:"История решений сохраняется";
  $("#stat-dedup").textContent=`${number.format(Math.max(0,stats.reports_count-stats.defects_count))} повторных сообщений объединено`;
  $("#nav-count").textContent=defects.filter(d=>["new","confirmed"].includes(d.status)).length;
  $("#urgent-list").innerHTML=stats.top_10.slice(0,4).map((d,i)=>`<button class="urgent-item" data-defect="${d.id}"><span class="urgent-rank">${String(i+1).padStart(2,"0")}</span><span><strong>${types[d.defect_type]} #${d.id}</strong><small>${d.confirmations_count} сообщ. · серьёзность ${d.max_severity}/5</small></span><span class="urgent-score">${badge(d)}</span></button>`).join("")||'<p class="empty">Нет дефектов для планирования.</p>';
  if (!map) initMap(stats.map);
  drawMap();drawTable();
  if(activeView==="report") initReportMap();
}
async function openDefect(id) {
  const dialog=$("#defect-dialog"), body=$("#defect-detail");
  if(!dialog.open) dialog.showModal();
  body.innerHTML='<p class="loading-inline">Загружаем объяснение…</p>';
  try {
    const d=await api(`/defects/${id}`);
    if(!dialog.open) return;
    body.innerHTML=`<div class="detail-heading"><h2>${types[d.defect_type]} #${d.id}</h2>${badge(d)}</div><div class="detail-location">${locationText(d)} · ${roads[d.road_class]}</div><span class="status-badge ${d.status}">${statuses[d.status]}</span><div class="detail-info"><span>Серьёзность <strong>${d.max_severity}/5</strong></span><span>Сообщений <strong>${d.confirmations_count}</strong></span><span>Ремонт <strong>${money(d.estimated_cost)}</strong></span></div><h3>Из чего складывается приоритет</h3>${Object.entries(d.explanation).map(([key,p])=>`<div class="factor-row"><div class="factor-label"><span>${factors[key]} · вес ${number.format(p.weight*100)}%</span><strong>+${score(p.contribution)}</strong></div><div class="factor-bar"><span style="width:${p.contribution*100}%"></span></div></div>`).join("")}<p class="detail-caption">Вклад = нормализованный фактор × вес. Сумма вкладов: ${score(d.priority)} из 1.<br>Первое сообщение: ${new Date(d.first_reported_at).toLocaleDateString("ru-RU")}. Стоимость демонстрационная.</p>${nextStatus[d.status]?`<form class="detail-status-form" id="status-form"><label>Следующий статус<select name="status"><option value="${nextStatus[d.status]}">${statuses[nextStatus[d.status]]}</option></select></label><button type="submit" class="button primary">Обновить</button></form>`:'<p class="detail-caption">Дефект устранён. Новое сообщение создаст новый дефект.</p>'}<ul class="history-list">${d.status_history.map(h=>`<li>${new Date(h.changed_at).toLocaleString("ru-RU")} · ${statuses[h.old_status]} → ${statuses[h.new_status]}</li>`).join("")}</ul>`;
    const form=$("#status-form");
    if(form)form.addEventListener("submit",event=>{event.preventDefault();busy(form,async()=>{
      await api(`/defects/${id}/status`,{method:"PATCH",body:JSON.stringify({status:form.elements.status.value})});
      invalidatePlan();await refresh();await openDefect(id);
    });});
  }catch(error){body.innerHTML=`<p class="error-text">${escapeHtml(error.message)}</p>`;}
}
function invalidatePlan() {
  dataVersion++;
  $("#plan-result").hidden=true;$("#plan-placeholder").hidden=false;
  $("#sensitivity-result").innerHTML="";
}
function renderPlan(plan) {
  $("#plan-placeholder").hidden=true;const target=$("#plan-result");target.hidden=false;
  const usage=plan.budget?plan.spent/plan.budget*100:0;
  target.innerHTML=`<div class="plan-metrics"><div class="plan-metric">Ремонтов в плане<strong>${plan.selected.length}</strong></div><div class="plan-metric">Расходы<strong>${money(plan.spent)}</strong></div><div class="plan-metric">Суммарный приоритет<strong>${score(plan.total_priority)}</strong></div></div><article class="card"><div class="plan-summary"><h2>Рекомендуемый план</h2><span>Остаток: ${money(plan.remaining)}</span></div><div class="budget-progress" aria-label="Использовано ${Math.round(usage)}% бюджета"><div style="width:${usage}%"></div></div>${plan.selected.length?plan.selected.map(d=>`<div class="plan-item">${badge(d)}<div class="plan-item-main"><strong>${types[d.defect_type]} #${d.id}</strong><small>${roads[d.road_class]} · ${d.confirmations_count} сообщ. · ${d.max_severity}/5</small></div><strong>${money(d.estimated_cost)}</strong><button class="row-detail" data-defect="${d.id}" aria-label="Объяснение выбора дефекта ${d.id}">↗</button></div>`).join(""):'<p class="empty">При этом бюджете нет подходящих ремонтов.</p>'}<details class="rejected-details"><summary>Почему остальные не вошли? <span class="count-pill">${plan.rejected.length}</span></summary>${plan.rejected.map(r=>`<div class="rejected-row"><span>${types[r.defect.defect_type]} #${r.defect.id} · ${money(r.defect.estimated_cost)}</span><span>${escapeHtml(r.reason)}</span></div>`).join("")}</details></article>`;
}
function drawWeights(weights) {
  currentWeights={...weights};
  $("#weight-sliders").innerHTML=Object.entries(weights).map(([key,value])=>`<div class="weight-control"><label for="weight-${key}">${factors[key]}<output id="output-${key}" for="weight-${key}">${Math.round(value*100)}%</output></label><input id="weight-${key}" type="range" min="0" max="100" step="1" value="${Math.round(value*100)}" data-weight="${key}"><small>${factorHints[key]}</small></div>`).join("");
  $$("[data-weight]").forEach(el=>el.addEventListener("input",()=>{
    weightsDirty=true;$("#weights-message").textContent="Есть несохранённые изменения. Расчёт использует сохранённые веса.";
    updateWeightTotal();invalidatePlan();
  }));
  updateWeightTotal();
}
function readWeightPercentages(){return Object.fromEntries($$("[data-weight]").map(el=>[el.dataset.weight,Number(el.value)]));}
function updateWeightTotal(){
  const total=Object.values(readWeightPercentages()).reduce((a,b)=>a+b,0);
  $("#weights-total").textContent=`${total}%`;$("#weights-total").classList.toggle("invalid",total!==100);
  $$("[data-weight]").forEach(el=>{$("#output-"+el.dataset.weight).textContent=el.value+"%";});
}
function assertSavedWeights(){if(weightsDirty)throw new Error("Сначала сохраните веса или обновите страницу, чтобы вернуть сохранённые значения.");}
document.addEventListener("click",event=>{
  const nav=event.target.closest("[data-view],[data-go]");if(nav)showView(nav.dataset.view||nav.dataset.go);
  const detail=event.target.closest("[data-defect]");if(detail)openDefect(Number(detail.dataset.defect));
  const kind=event.target.closest("[data-kind]");if(kind){mapKind=kind.dataset.kind;$$("[data-kind]").forEach(b=>b.classList.toggle("selected",b===kind));drawMap();}
  const preset=event.target.closest("[data-budget]");if(preset){$("#budget").value=preset.dataset.budget;$$("[data-budget]").forEach(b=>b.classList.toggle("selected",b===preset));invalidatePlan();}
});
$(".brand").addEventListener("click",()=>showView("map"));
window.addEventListener("hashchange",()=>showView(location.hash.slice(1)));
$("#close-dialog").addEventListener("click",()=>$("#defect-dialog").close());
$("#defect-dialog").addEventListener("click",event=>{if(event.target===$("#defect-dialog")){const r=event.target.getBoundingClientRect();if(event.clientX<r.left||event.clientX>r.right||event.clientY<r.top||event.clientY>r.bottom)event.target.close();}});
$("#map-status").addEventListener("change",drawMap);
$("#table-kind").addEventListener("change",drawTable);$("#table-status").addEventListener("change",drawTable);
$("#severity").addEventListener("input",event=>{$("#severity-value").textContent=event.target.value+" из 5";});
[$("#report-lat"),$("#report-lon")].forEach(el=>el.addEventListener("change",updateReportMarker));
$("#budget").addEventListener("input",()=>{invalidatePlan();$$("[data-budget]").forEach(b=>b.classList.toggle("selected",b.dataset.budget===$("#budget").value));});
$("#sensitivity-factor").addEventListener("change",()=>{dataVersion++;$("#sensitivity-result").innerHTML="";});
$("#report-form").addEventListener("submit",event=>{event.preventDefault();const form=event.target;busy(form,async()=>{
  const data=Object.fromEntries(new FormData(form));for(const key of ["lat","lon","severity"])data[key]=Number(data[key]);
  data.description=data.description.trim()||null;
  const result=await api("/reports",{method:"POST",body:JSON.stringify(data)});
  $("#report-result").textContent=`Сообщение #${result.id} принято. Дефект #${result.defect_id} доступен на карте и в реестре.`;
  form.elements.description.value="";invalidatePlan();await refresh();
});});
$("#plan-form").addEventListener("submit",event=>{event.preventDefault();busy(event.target,async()=>{
  assertSavedWeights();const version=dataVersion;
  const result=await api("/plan",{method:"POST",body:JSON.stringify({budget:Number($("#budget").value)})});
  if(version===dataVersion)renderPlan(result);
});});
$("#sensitivity-form").addEventListener("submit",event=>{event.preventDefault();busy(event.target,async()=>{
  assertSavedWeights();if(!$("#plan-form").reportValidity())return;const version=dataVersion;
  const result=await api("/plan/sensitivity",{method:"POST",body:JSON.stringify({budget:Number($("#budget").value),factor:$("#sensitivity-factor").value})});
  if(version!==dataVersion)return;renderPlan(result.baseline);
  $("#sensitivity-result").innerHTML=`<div class="sensitivity-result-grid">${result.scenarios.map(s=>`<div class="scenario ${s.selection_changed?"changed":""}"><strong>${s.change_percent>0?"+":""}${s.change_percent}% · ${s.selection_changed?"Состав изменился":"Выбор устойчив"}</strong><span>${s.plan.selected.length} ремонтов · ${money(s.plan.spent)}</span><br><span>Суммарный приоритет: ${score(s.plan.total_priority)}</span>${s.selection_changed?`<br>Добавлены: ${s.added_ids.map(id=>"#"+id).join(", ")||"—"}<br>Исключены: ${s.removed_ids.map(id=>"#"+id).join(", ")||"—"}`:"<br>Тот же набор дефектов в плане."}</div>`).join("")}</div>`;
});});
$("#normalize-weights").addEventListener("click",()=>{
  const values=readWeightPercentages(),sum=Object.values(values).reduce((a,b)=>a+b,0);
  if(!sum){notice("Хотя бы один вес должен быть больше нуля.");return;}
  const parts=Object.entries(values).map(([key,value])=>({key,value:Math.floor(value/sum*100),remainder:value/sum*100%1}));
  let remaining=100-parts.reduce((a,b)=>a+b.value,0);
  [...parts].sort((a,b)=>b.remainder-a.remainder).forEach(p=>{if(remaining>0){p.value++;remaining--;}});
  parts.forEach(p=>{$("#weight-"+p.key).value=p.value;});weightsDirty=true;updateWeightTotal();invalidatePlan();
  $("#weights-message").textContent="Веса нормализованы. Нажмите «Сохранить веса».";
});
$("#weights-form").addEventListener("submit",event=>{event.preventDefault();busy(event.target,async()=>{
  const percentages=readWeightPercentages();if(Object.values(percentages).reduce((a,b)=>a+b,0)!==100)throw new Error("Сумма весов должна быть 100%. Используйте нормализацию.");
  const result=await api("/settings/weights",{method:"PUT",body:JSON.stringify(Object.fromEntries(Object.entries(percentages).map(([key,v])=>[key,v/100])))});
  drawWeights(result);weightsDirty=false;invalidatePlan();await refresh();$("#weights-message").textContent="Сохранено. Приоритеты пересчитаны, старый план сброшен.";
});});
async function start(){showView(location.hash.slice(1)||"map");try{await refresh();drawWeights(await api("/settings/weights"));}catch(error){notice(error.message);$("#map-count").textContent="Нет данных";$("#urgent-list").innerHTML='<p class="empty">Данные недоступны. Обновите страницу после запуска сервера.</p>';}}
start();
