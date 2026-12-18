/** Photo helpers: GPS from JPEG EXIF and in-browser downscaling before upload. */

/** Read GPS coordinates from a JPEG's EXIF block. Returns {lat, lon} or null. */
export async function readGps(file) {
  if (file.type !== "image/jpeg") return null;
  try {
    const view = new DataView(await file.slice(0, 512 * 1024).arrayBuffer());
    if (view.getUint16(0) !== 0xffd8) return null;
    let offset = 2;
    while (offset + 10 < view.byteLength) {
      const marker = view.getUint16(offset);
      if ((marker & 0xff00) !== 0xff00) return null;
      const size = view.getUint16(offset + 2);
      if (marker === 0xffe1 && view.getUint32(offset + 4) === 0x45786966) {
        return parseGps(view, offset + 10);
      }
      if (marker === 0xffda) return null; // image data started, no EXIF
      offset += 2 + size;
    }
  } catch {
    // Damaged or unusual EXIF: the location is simply not prefilled.
  }
  return null;
}

function parseGps(view, tiff) {
  const little = view.getUint16(tiff) === 0x4949;
  const u16 = (o) => view.getUint16(tiff + o, little);
  const u32 = (o) => view.getUint32(tiff + o, little);
  const entries = (ifd) =>
    Array.from({ length: u16(ifd) }, (_, i) => {
      const entry = ifd + 2 + i * 12;
      return { tag: u16(entry), value: entry + 8 };
    });
  const pointer = entries(u32(4)).find((e) => e.tag === 0x8825);
  if (!pointer) return null;
  const tags = new Map(entries(u32(pointer.value)).map((e) => [e.tag, e.value]));
  const coordinate = (refTag, valueTag) => {
    if (!tags.has(refTag) || !tags.has(valueTag)) return null;
    const ref = String.fromCharCode(view.getUint8(tiff + tags.get(refTag)));
    const at = u32(tags.get(valueTag));
    const [deg, min, sec] = [0, 1, 2].map((i) => u32(at + i * 8) / (u32(at + i * 8 + 4) || 1));
    const value = deg + min / 60 + sec / 3600;
    return ref === "S" || ref === "W" ? -value : value;
  };
  const lat = coordinate(1, 2),
    lon = coordinate(3, 4);
  if (lat === null || lon === null || !Number.isFinite(lat) || !Number.isFinite(lon)) return null;
  if (Math.abs(lat) > 90 || Math.abs(lon) > 180 || (lat === 0 && lon === 0)) return null;
  return { lat, lon };
}

/** Downscale to a JPEG Blob (max side in px). Browsers apply EXIF rotation themselves. */
export async function downscale(file, maxSide = 1600) {
  let bitmap;
  try {
    bitmap = await createImageBitmap(file);
  } catch {
    throw new Error("Браузер не смог открыть это фото. Попробуйте JPG или PNG.");
  }
  const scale = Math.min(1, maxSide / Math.max(bitmap.width, bitmap.height));
  const canvas = Object.assign(document.createElement("canvas"), {
    width: Math.round(bitmap.width * scale),
    height: Math.round(bitmap.height * scale),
  });
  canvas.getContext("2d").drawImage(bitmap, 0, 0, canvas.width, canvas.height);
  bitmap.close();
  return new Promise((resolve, reject) =>
    canvas.toBlob(
      (blob) => (blob ? resolve(blob) : reject(new Error("Не удалось подготовить фото."))),
      "image/jpeg",
      0.86,
    ),
  );
}
