/**
 * EXIF-ориентация загружаемых изображений — порт static/js/image-orientation.js.
 *
 * Зачем это вообще нужно. Фотография с телефона хранится как есть, а поворот
 * записан отдельным тегом EXIF. Браузер этот тег при показе учитывает, а
 * canvas и большинство серверных обработчиков — нет, поэтому аватар,
 * выглядевший в предпросмотре правильно, приезжал на сайт лежащим на боку.
 *
 * Лечение — перекодировать снимок так, чтобы поворот оказался в самих
 * пикселях, а EXIF исчез. Только для файлов, где ориентация не единица:
 * скриншоты и картинки из интернета и так стоят прямо, а лишнее перекодирование
 * стоило бы им качества.
 *
 * `bindCroppieImage` из оригинала сюда не переехал: croppie в Next ещё нет.
 * Он появится вместе с первой страницей, где режут аватар (кабинет
 * специалиста), — тогда же и обёртка.
 */

const MAX_UPLOAD_BYTES = 5 * 1024 * 1024;

function readAscii(view: DataView, offset: number, length: number): string {
  if (offset < 0 || offset + length > view.byteLength) return "";
  let result = "";
  for (let i = 0; i < length; i += 1) {
    result += String.fromCharCode(view.getUint8(offset + i));
  }
  return result;
}

function parseExifOrientation(view: DataView, segmentStart: number, segmentLength: number): number {
  if (segmentLength < 14 || readAscii(view, segmentStart, 6) !== "Exif\0\0") return 1;

  const tiffStart = segmentStart + 6;
  const byteOrder = readAscii(view, tiffStart, 2);
  const littleEndian = byteOrder === "II";
  if (!littleEndian && byteOrder !== "MM") return 1;
  if (view.getUint16(tiffStart + 2, littleEndian) !== 42) return 1;

  const firstIfdOffset = view.getUint32(tiffStart + 4, littleEndian);
  const ifdStart = tiffStart + firstIfdOffset;
  if (ifdStart < tiffStart || ifdStart + 2 > view.byteLength) return 1;

  const entryCount = view.getUint16(ifdStart, littleEndian);
  for (let i = 0; i < entryCount; i += 1) {
    const entryOffset = ifdStart + 2 + i * 12;
    if (entryOffset + 12 > view.byteLength) return 1;

    const tag = view.getUint16(entryOffset, littleEndian);
    if (tag !== 0x0112) continue;

    const type = view.getUint16(entryOffset + 2, littleEndian);
    const count = view.getUint32(entryOffset + 4, littleEndian);
    if (type !== 3 || count < 1) return 1;

    const orientation = view.getUint16(entryOffset + 8, littleEndian);
    return orientation >= 1 && orientation <= 8 ? orientation : 1;
  }

  return 1;
}

/**
 * Значение тега Orientation, 1 — «стоит прямо».
 *
 * Читаются первые 256 КБ: EXIF лежит в начале файла, и тянуть в память
 * двадцатимегабайтный снимок ради двух байт незачем. Любая неожиданность в
 * разборе даёт 1 — то есть «не трогать файл», самый безопасный исход.
 */
export async function readImageOrientation(file: File): Promise<number> {
  if (!file || typeof file.arrayBuffer !== "function") return 1;

  try {
    const buffer = await file.slice(0, 256 * 1024).arrayBuffer();
    const view = new DataView(buffer);
    if (view.byteLength < 4 || view.getUint16(0, false) !== 0xffd8) return 1;

    let offset = 2;
    while (offset + 4 <= view.byteLength) {
      if (view.getUint8(offset) !== 0xff) {
        offset += 1;
        continue;
      }

      const marker = view.getUint8(offset + 1);
      offset += 2;

      if (marker === 0xd9 || marker === 0xda) break;
      if (marker >= 0xd0 && marker <= 0xd7) continue;
      if (offset + 2 > view.byteLength) break;

      const segmentLength = view.getUint16(offset, false);
      if (segmentLength < 2 || offset + segmentLength > view.byteLength) break;

      if (marker === 0xe1) {
        const orientation = parseExifOrientation(view, offset + 2, segmentLength - 2);
        if (orientation !== 1) return orientation;
      }

      offset += segmentLength;
    }
  } catch (error) {
    console.warn("Не удалось прочитать ориентацию изображения:", error);
  }

  return 1;
}

function canvasToBlob(canvas: HTMLCanvasElement, type: string, quality: number): Promise<Blob> {
  return new Promise((resolve, reject) => {
    canvas.toBlob(
      (blob) => (blob ? resolve(blob) : reject(new Error("Не удалось закодировать изображение"))),
      type,
      quality,
    );
  });
}

/**
 * Декодирование через <img>, а не createImageBitmap.
 *
 * Опция `imageOrientation` у createImageBitmap частью браузеров молча
 * игнорируется (Safari < 16.4), и снимок разворачивался ещё раз — то есть
 * лечение давало ровно ту болезнь, от которой лечило. Тег <img> применяет EXIF
 * везде одинаково, потому что иначе он показывал бы фотографии боком.
 */
async function decodeOrientedImage(file: File): Promise<HTMLImageElement> {
  const objectUrl = URL.createObjectURL(file);
  try {
    return await new Promise<HTMLImageElement>((resolve, reject) => {
      const image = new Image();
      image.onload = () => resolve(image);
      image.onerror = reject;
      image.src = objectUrl;
    });
  } finally {
    URL.revokeObjectURL(objectUrl);
  }
}

/**
 * Файл, готовый к отправке: поворот запечён в пиксели, EXIF отброшен.
 *
 * Файл с ориентацией 1 возвращается как есть — без потери качества на
 * перекодировании. MPO (двойной кадр со стереокамер) перекодируется всегда:
 * второй кадр внутри такого файла на сервере читается как мусор.
 *
 * Три захода по качеству — потому что предел загрузки 5 МБ, и снимок с
 * современного телефона в 0.92 в него не всегда влезает.
 */
export async function normalizeImageOrientation(file: File): Promise<File> {
  if (!file) return file;

  const isMpo =
    /\.(mpo)$/i.test(file.name || "") ||
    file.type === "image/mpo" ||
    file.type === "image/x-mpo";
  const orientation = await readImageOrientation(file);
  if (!isMpo && orientation === 1) return file;

  const image = await decodeOrientedImage(file);
  const width = image.naturalWidth || image.width;
  const height = image.naturalHeight || image.height;

  const canvas = document.createElement("canvas");
  canvas.width = width;
  canvas.height = height;

  const ctx = canvas.getContext("2d");
  if (!ctx) return file;
  // Картинка уже развёрнута браузером, поэтому рисуем как есть: ручной
  // transform здесь и был бы тем самым вторым поворотом.
  ctx.drawImage(image, 0, 0, width, height);

  let blob = await canvasToBlob(canvas, "image/jpeg", 0.92);
  if (blob.size > MAX_UPLOAD_BYTES) blob = await canvasToBlob(canvas, "image/jpeg", 0.84);
  if (blob.size > MAX_UPLOAD_BYTES) blob = await canvasToBlob(canvas, "image/jpeg", 0.76);

  const baseName = (file.name || "image").replace(/\.[^.]+$/, "");
  return new File([blob], `${baseName}.jpg`, {
    type: "image/jpeg",
    lastModified: file.lastModified || Date.now(),
  });
}
