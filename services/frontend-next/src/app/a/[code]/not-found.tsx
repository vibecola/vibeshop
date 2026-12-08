import { ArticleMissing } from "@/components/applink/ArticleMissing";

/**
 * Экран снятой с публикации статьи. Живёт рядом со страницей, а не в общем
 * src/app/not-found.tsx, ради кода ответа с правильным содержимым: notFound()
 * из page.tsx отдаёт 404 и рисует именно этот файл, так что краулер получает
 * честный статус, а человек — понятную страницу с кнопкой установки, а не
 * общесайтовую «страница не найдена».
 */
export default function ArticleNotFound() {
  return <ArticleMissing />;
}
