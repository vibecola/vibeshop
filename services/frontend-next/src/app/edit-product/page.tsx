import { redirect } from "next/navigation";

/**
 * `/edit-product` без id — редактировать нечего. Порт того же редиректа из
 * `services/frontend/routers/companies.py`: адрес живёт в старых закладках и
 * в истории браузера, и 404 на нём выглядел бы как пропавший раздел.
 */
export default function EditProductWithoutId(): never {
  redirect("/add-product");
}
