"use client";

import { Icon, type IconName } from "@/components/icons";

/**
 * Пустой экран и плитка-скелетон — общие на каталог и избранное.
 *
 * Оба экрана рисуют одну и ту же сетку из одних и тех же плиток, и «пусто»,
 * «не нашлось» и «не загрузилось» у них выглядят одинаково. В оригиналах это
 * были два набора блоков в двух шаблонах — и они уже начали расходиться в
 * размерах значка и отступах.
 *
 * Похожая пара живёт внутри `app/products/ProductsClient.tsx`, и объединять её
 * с этой **нельзя**, пока товары компании не уедут со шрифта на SVG. Там значок
 * приходит строкой и рисуется лигатурой (`material-symbols-outlined`), здесь —
 * это `IconName` и инлайновый контур. Свести их сейчас значит либо протащить
 * шрифт на экраны, где его уже нет, либо переписать чужой экран на SVG заодно
 * с этим переездом. Общими они станут в тот день, когда тело кабинета целиком
 * перейдёт на `Icon`, — и это будет одна правка, а не разбор двух историй.
 */

export function SkeletonTile() {
  return (
    <div className="overflow-hidden rounded-xl border border-gray-100 bg-white">
      <div className="aspect-[4/3] w-full animate-pulse bg-gray-200" />
      <div className="flex flex-col gap-1.5 p-2.5 md:p-4">
        <div className="h-3 w-[92%] animate-pulse rounded bg-gray-200" />
        <div className="h-3 w-[64%] animate-pulse rounded bg-gray-200" />
        <div className="mt-0.5 h-2.5 w-[40%] animate-pulse rounded bg-gray-200" />
        <div className="h-3.5 w-[55%] animate-pulse rounded bg-gray-200" />
      </div>
    </div>
  );
}

export function EmptyState({
  icon,
  iconClass = "text-gray-300",
  title,
  text,
  disc = false,
  children,
}: {
  icon: IconName;
  iconClass?: string;
  title: string;
  text: string;
  /** Значок в сером квадрате — для «раздел ещё пуст», а не для ошибки. */
  disc?: boolean;
  children?: React.ReactNode;
}) {
  return (
    <div className="flex flex-1 flex-col items-center justify-center gap-3.5 px-8 py-16 text-center">
      {disc ? (
        <div className="flex size-[88px] items-center justify-center rounded-[22px] bg-[#f0f2f4]">
          <Icon name={icon} className={`text-[44px] ${iconClass}`} />
        </div>
      ) : (
        <Icon name={icon} className={`text-[52px] ${iconClass}`} />
      )}
      <div className="flex flex-col gap-1.5">
        <p className="text-[19px] font-bold leading-6 text-neutral-text">{title}</p>
        <p className="max-w-sm text-sm leading-5 text-neutral-text-secondary">{text}</p>
      </div>
      {children}
    </div>
  );
}
