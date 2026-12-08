/**
 * Обложка ролика: кадр целиком, поля закрашены им же.
 *
 * Транскодер сохраняет ориентацию исходника, поэтому в одной сетке всегда и
 * вертикальные ролики, и горизонтальные. Плитка постоянного соотношения с
 * `object-cover` срезала бы у горизонтального постера половину ширины, а
 * плитки по настоящим пропорциям дали бы рваную сетку с дырами между рядами.
 * Постер вписан целиком, а поля за ним закрашены тем же кадром, размытым и
 * растянутым: браузер скачивает картинку один раз, адрес тот же.
 *
 * Отдельный файл, потому что плиток с обложкой две: лента кабинета и очередь
 * модерации. Решение «обложка не обрезается» одно на обе, и записано оно должно
 * быть один раз: разойдясь, два экрана показали бы один и тот же ролик по-
 * разному, и спор о том, какой из них прав, начался бы с чтения двух разметок.
 *
 * Наложения (кнопка запуска, полоса обработки, длительность) остаются у самих
 * плиток: они отвечают на разные вопросы и в разных местах стоят по-разному.
 */

export function VideoPoster({ url }: { url: string | null }) {
  if (!url) {
    return (
      <div className="flex size-full items-center justify-center bg-[#f0f2f4]">
        <span className="material-symbols-outlined text-4xl text-gray-300 md:text-5xl">
          movie
        </span>
      </div>
    );
  }

  return (
    <>
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img
        src={url}
        alt=""
        aria-hidden="true"
        loading="lazy"
        className="absolute inset-0 size-full scale-110 object-cover blur-xl saturate-150"
      />
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img
        src={url}
        alt=""
        loading="lazy"
        className="relative size-full object-contain"
      />
    </>
  );
}
