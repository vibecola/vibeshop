/**
 * Скелетон формы проекта — порт блока #project-skeleton из projects.html.
 *
 * Повторяет крупные блоки формы, а не рисует общий серый прямоугольник: когда
 * данные приезжают, разметка не прыгает, потому что места под поля уже
 * отведены ровно те же.
 */
export function EditorSkeleton() {
  return (
    <div className="flex flex-col gap-6">
      <div className="animate-pulse rounded-xl border border-gray-100 bg-white p-5 shadow-sm md:p-8 dark:border-gray-700 dark:bg-[#1a2632]">
        <div className="mb-6 h-5 w-44 rounded bg-gray-200 dark:bg-gray-700" />
        <div className="space-y-5">
          <div className="space-y-1.5">
            <div className="h-4 w-32 rounded bg-gray-200 dark:bg-gray-700" />
            <div className="h-11 w-full rounded-lg bg-gray-200 dark:bg-gray-700" />
          </div>
          <div className="space-y-1.5">
            <div className="h-4 w-40 rounded bg-gray-200 dark:bg-gray-700" />
            <div className="h-28 w-full rounded-lg bg-gray-200 dark:bg-gray-700" />
          </div>
        </div>
      </div>

      <div className="animate-pulse rounded-xl border border-gray-100 bg-white p-5 shadow-sm md:p-8 dark:border-gray-700 dark:bg-[#1a2632]">
        <div className="mb-6 h-5 w-52 rounded bg-gray-200 dark:bg-gray-700" />
        <div className="grid grid-cols-2 gap-4 sm:grid-cols-4">
          <div className="aspect-square rounded-xl bg-gray-200 dark:bg-gray-700" />
          <div className="aspect-square rounded-xl bg-gray-200 dark:bg-gray-700" />
          <div className="aspect-square rounded-xl bg-gray-200 dark:bg-gray-700" />
        </div>
      </div>
    </div>
  );
}
