import Link from "next/link";

export default function NotFound() {
  return (
    <main className="mx-auto flex min-h-[60vh] max-w-page-narrow flex-col items-center justify-center px-4 text-center">
      <p className="mb-2 text-5xl font-bold text-primary">404</p>
      <h1 className="mb-3 text-2xl font-bold text-neutral-text">
        Страница не найдена
      </h1>
      <p className="mb-6 text-neutral-text-secondary">
        Возможно, страница была удалена или ссылка набрана с ошибкой.
      </p>
      <Link
        href="/"
        className="rounded-lg bg-primary px-5 py-2.5 font-bold text-white hover:bg-primary-dark"
      >
        На главную
      </Link>
    </main>
  );
}
