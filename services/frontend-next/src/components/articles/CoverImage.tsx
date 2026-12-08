/**
 * Обложка статьи, вписанная в рамку целиком, а не обрезанная по ней. Размеров
 * обложки API не отдаёт, а портрет в горизонтальной рамке с обрезкой терял
 * голову. Пустые края закрывает размытая копия того же файла, второго запроса
 * за ней браузер не делает.
 *
 * Рамку задаёт родитель: `relative`, `overflow-hidden` и пропорции. Нужна только
 * плиткам «Другие статьи», где ряд обязан быть ровным. Сама страница статьи и
 * редактор показывают обложку без рамки, в её собственных пропорциях.
 */
export function CoverImage({
  src,
  alt = "",
  fetchPriority,
  loading,
}: {
  src: string;
  alt?: string;
  fetchPriority?: "high";
  loading?: "lazy";
}) {
  return (
    <>
      <img
        src={src}
        alt=""
        aria-hidden
        loading={loading}
        className="absolute inset-0 size-full scale-110 object-cover blur-2xl"
      />
      <img
        src={src}
        alt={alt}
        fetchPriority={fetchPriority}
        loading={loading}
        className="relative size-full object-contain"
      />
    </>
  );
}
