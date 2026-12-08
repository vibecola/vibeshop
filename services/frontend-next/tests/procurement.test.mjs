import assert from "node:assert/strict";
import test from "node:test";

import { money, plural } from "../src/lib/format.ts";
import {
  agoLabel,
  audienceLine,
  budgetToKopecks,
  changeLine,
  collectNew,
  deadlineLabel,
  detailsOfProject,
  detailsSummary,
  draftsFromParse,
  reviewFingerprint,
  reviewedDrafts,
  emptyDraft,
  EMPTY_DETAILS,
  fileRefusal,
  filterCategories,
  formatBudgetInput,
  itemPriceText,
  kopecksToBudget,
  offerDates,
  offerGroup,
  offerTermsText,
  offerTotal,
  offerTotalText,
  orderCategories,
  overBudget,
  requestInputs,
  requestsLine,
  requestsRefusal,
  uncategorized,
  requestState,
  priceChange,
  projectPatch,
  revisionTitle,
  rewardText,
  sortOffers,
  sortRequests,
} from "../src/lib/procurement-logic.ts";

/** Разряды в `money` разделены неразрывным пробелом: сравниваем с обычным. */
const plain = (text) => text?.replace(/\s/g, " ");

test("разбор текста: заявки в черновик, ключи по порядку", () => {
  const drafts = draftsFromParse(
    [
      { text: "Люстра, латунь", category_id: 12, category_name: "Люстры", companies_count: 4 },
      { text: "Торшер", category_id: null, category_name: null, companies_count: null },
    ],
    5,
  );
  assert.deepEqual(drafts.map((draft) => draft.key), [5, 6]);
  assert.equal(drafts[0].aiCategoryId, 12);
  assert.equal(drafts[1].categoryId, null);
});

test("отправка заявок: нетронутая категория — ai, изменённая — designer, без категории источника нет", () => {
  const [lamp, floor] = draftsFromParse(
    [
      { text: " Люстра ", category_id: 12, category_name: "Люстры", companies_count: 4 },
      { text: "Торшер", category_id: 13, category_name: "Торшеры", companies_count: 2 },
    ],
    1,
  );
  const body = requestInputs([
    lamp,
    { ...floor, categoryId: 20, categoryName: "Светильники" },
    { ...emptyDraft(3), text: "Бра" },
    { ...emptyDraft(4), text: "   " },
    { ...emptyDraft(5), text: "Кресло", categoryId: 30, categoryName: "Кресла" },
  ]);
  assert.deepEqual(body, [
    { text: "Люстра", category_id: 12, category_source: "ai" },
    { text: "Торшер", category_id: 20, category_source: "designer" },
    { text: "Кресло", category_id: 30, category_source: "designer" },
  ]);
  // «Бра» без категории не уходит: мастер спросил про неё до отправки.
  assert.deepEqual(
    uncategorized([lamp, { ...emptyDraft(3), text: "Бра" }, { ...emptyDraft(4), text: "  " }]).map((d) => d.text),
    ["Бра"],
  );
});

test("отправка заявок: пустой список и больше тридцати не уходят", () => {
  assert.equal(requestsRefusal([]), "Добавьте хотя бы одну заявку");
  assert.equal(requestsRefusal([emptyDraft(1)]), "Добавьте хотя бы одну заявку");
  const many = Array.from({ length: 31 }, (_, index) => ({ ...emptyDraft(index), text: "Стул" }));
  assert.equal(requestsRefusal(many), "Не больше 30 заявок за раз");
  assert.equal(requestsRefusal(many.slice(0, 30)), null);
});

test("состояние заявки", () => {
  const base = { is_closed: false, category_id: 5, category_source: "ai" };
  assert.equal(requestState(base), "ready");
  assert.equal(requestState({ ...base, category_source: "designer" }), "ready");
  // Категорию сняли при новом тексте: pending важнее старого id.
  assert.equal(requestState({ ...base, category_source: "pending" }), "determining");
  assert.equal(requestState({ ...base, category_source: "failed" }), "need_category");
  assert.equal(requestState({ ...base, category_id: null }), "need_category");
  assert.equal(requestState({ ...base, is_closed: true, category_source: "failed" }), "closed");
});

test("заявки: открытые сверху, порядок внутри сохраняется", () => {
  const sorted = sortRequests([
    { id: 1, is_closed: true },
    { id: 2, is_closed: false },
    { id: 3, is_closed: true },
    { id: 4, is_closed: false },
  ]);
  assert.deepEqual(sorted.map((item) => item.id), [2, 4, 1, 3]);
});

test("строка проекта: число заявок и сколько открыто", () => {
  assert.equal(requestsLine(5, 5, plural), "5 заявок");
  assert.equal(requestsLine(1, 1, plural), "1 заявка");
  assert.equal(requestsLine(5, 3, plural), "3 из 5 открыто");
  assert.equal(requestsLine(0, 0, plural), "нет заявок");
});

test("кто видит проект: число согласовано, без категорий строки нет", () => {
  assert.equal(audienceLine(null, 0, plural), null);
  assert.equal(audienceLine(0, 0, plural), "Пока нет подходящих компаний");
  assert.equal(audienceLine(1, 0, plural), "Видит 1 компания");
  assert.equal(audienceLine(14, 0, plural), "Видят 14 компаний");
  assert.equal(audienceLine(11, 1, plural), "Видят 11 компаний · открыла 1");
  assert.equal(audienceLine(21, 3, plural), "Видит 21 компания · открыли 3");
});

test("правка проекта: PATCH несёт только изменившееся", () => {
  const project = {
    title: "Квартира на Соколе",
    city_id: 3,
    budget_kopecks: 18_000_000,
    deadline: "2026-12-01",
    client_note: null,
    client_name: null,
    client_phone: null,
  };
  const same = detailsOfProject(project);
  assert.deepEqual(same, { ...EMPTY_DETAILS, cityId: "3", budget: "180 000", deadline: "2026-12-01" });
  assert.deepEqual(projectPatch(project, project.title, same), {});
  // Пустое название не уходит: сервер его не примет.
  assert.deepEqual(projectPatch(project, "  ", same), {});
  assert.deepEqual(
    projectPatch(project, "Дом", { ...same, cityId: "", budget: "", note: " для кухни " }),
    { title: "Дом", city_id: null, budget_kopecks: null, client_note: "для кухни" },
  );
});

test("свёрнутые детали мастера: что заполнено, одной строкой", () => {
  assert.equal(detailsSummary(EMPTY_DETAILS, null, money, 2026), null);
  assert.equal(
    plain(detailsSummary({ ...EMPTY_DETAILS, budget: "180 000", deadline: "2026-12-01" }, "Казань", money, 2026)),
    "Казань · до 180 000 ₽ · к 1 декабря",
  );
});

test("сумма предложения: «от», когда точной нет", () => {
  const exact = [
    { final_price_kopecks: 450_000, price_from: false },
    { final_price_kopecks: 50_000, price_from: false },
  ];
  assert.deepEqual(offerTotal(exact), { kopecks: 500_000, from: false });
  assert.equal(plain(offerTotalText(exact, money)), "5 000 ₽");
  assert.equal(
    plain(offerTotalText([...exact, { final_price_kopecks: null, price_from: false }], money)),
    "от 5 000 ₽",
  );
  assert.equal(plain(offerTotalText([{ final_price_kopecks: 100_000, price_from: true }], money)), "от 1 000 ₽");
  assert.equal(offerTotalText([{ final_price_kopecks: null, price_from: false }], money), null);
  assert.equal(itemPriceText({ final_price_kopecks: null, price_from: false }, money), "Цена по запросу");
  assert.equal(plain(itemPriceText({ final_price_kopecks: 100_000, price_from: true }, money)), "от 1 000 ₽");
});

test("поиск категорий по пути", () => {
  const categories = [{ path: "Свет / Люстры" }, { path: "Мебель / Кресла" }];
  assert.deepEqual(filterCategories(categories, " люстр "), [{ path: "Свет / Люстры" }]);
  assert.deepEqual(filterCategories(categories, ""), categories);
});

test("бюджет: рубли в поле, копейки на сервере", () => {
  assert.equal(formatBudgetInput("180000р"), "180 000");
  assert.equal(budgetToKopecks("180 000"), 18_000_000);
  assert.equal(budgetToKopecks(""), null);
  assert.equal(kopecksToBudget(18_000_000), "180 000");
  assert.equal(kopecksToBudget(null), "");
});

test("файлы: тип, размер и лимит двадцати", () => {
  const pdf = { name: "план.pdf", type: "application/pdf", size: 10 };
  assert.equal(fileRefusal(pdf, 0), null);
  assert.ok(fileRefusal(pdf, 20));
  assert.ok(fileRefusal({ ...pdf, size: 51 * 1024 * 1024 }, 0));
  assert.equal(fileRefusal({ name: "IMG.HEIC", type: "", size: 10 }, 0), null);
  assert.ok(fileRefusal({ name: "смета.xlsx", type: "application/vnd.ms-excel", size: 10 }, 0));
});

test("категории: текущая сверху, без компаний в конце", () => {
  const list = [
    { id: 1, companies_count: 0 },
    { id: 2, companies_count: 3 },
    { id: 3, companies_count: 0 },
  ];
  assert.deepEqual(orderCategories(list, 3).map((c) => c.id), [3, 2, 1]);
});

test("срок: год только чужой, без сдвига пояса", () => {
  assert.equal(deadlineLabel("2026-12-15", 2026), "15 декабря");
  assert.equal(deadlineLabel("2027-01-01", 2026), "1 января 2027");
});

test("бюджет сравнивается с ценой на всё количество", () => {
  assert.equal(overBudget(100_00, null, 90_00), 10_00);
  assert.equal(overBudget(100_00, null, 100_00), null);
  assert.equal(overBudget(100_00, 3, 250_00), 50_00);
  assert.equal(overBudget(100_00, 1.5, 149_00), 1_00);
  assert.equal(overBudget(null, 3, 250_00), null);
  assert.equal(overBudget(100_00, 3, null), null);
});

test("строка изменения цены из previous", () => {
  const none = { discount_kind: null, discount_value: null };
  const off = { discount_kind: "percent", discount_value: 10 };
  const was = (price, extra = none) => ({ final_price_kopecks: price, ...extra });

  assert.equal(priceChange(was(100), null, money), null);
  assert.equal(priceChange(was(100), was(100, off), money), null);

  const up = priceChange(was(172_000_00), was(159_000_00, off), money);
  assert.equal(up.dir, "up");
  assert.equal(plain(up.text), "Было 159 000 ₽, компания убрала скидку");

  const down = priceChange(was(178_200_00, off), was(198_000_00), money);
  assert.equal(down.dir, "down");
  assert.equal(plain(down.text), "Было 198 000 ₽, компания дала скидку");

  assert.equal(plain(priceChange(was(150_00), was(100_00), money).text), "Цена выросла, было 100 ₽");
});

test("вознаграждение: процент и рубли", () => {
  assert.equal(rewardText("percent", 5, money), "5% от выручки");
  assert.equal(plain(rewardText("amount", 10_000_00, money)), "10 000 ₽");
  assert.equal(rewardText(null, null, money), null);
});

test("порядок предложений: новые, просмотренные, выбранное, отклонённые", () => {
  const offers = [
    { id: 1, status: "rejected", is_new: true },
    { id: 2, status: "sent", is_new: false },
    { id: 3, status: "sent", is_new: true },
    { id: 4, status: "accepted", is_new: false },
    { id: 5, status: "sent", is_new: false },
  ];
  assert.deepEqual(sortOffers(offers, new Set([5])).map((offer) => offer.id), [3, 5, 2, 4, 1]);
  assert.equal(offerGroup(offers[0]), "rejected");
  assert.equal(offerGroup(offers[4], new Set([5])), "new");
});

test("пометка «Новое» переживает перечитывание", () => {
  const first = collectNew(new Set(), [{ id: 1, is_new: true }, { id: 2, is_new: false }]);
  const second = collectNew(first, [{ id: 1, is_new: false }, { id: 3, is_new: true }]);
  assert.deepEqual([...second].sort(), [1, 3]);
});

test("изменения ревизии словами", () => {
  const item = (price, extra = {}) => ({
    name: "Диван Норд",
    price_kopecks: price,
    discount_kind: null,
    discount_value: null,
    final_price_kopecks: price,
    ...extra,
  });

  const changed = changeLine(
    {
      type: "item_changed",
      before: item(159_000_00, {
        discount_kind: "amount",
        discount_value: 13_000_00,
        final_price_kopecks: 146_000_00,
      }),
      after: item(172_000_00),
    },
    money,
  );
  assert.equal(changed.heading, "Диван Норд");
  assert.equal(plain(changed.was), "146 000 ₽ (159 000 ₽ − 13 000 ₽)");
  assert.equal(plain(changed.now), "172 000 ₽");

  const added = changeLine({ type: "item_added", before: null, after: item(100_00) }, money);
  assert.equal(added.heading, "Добавлен: Диван Норд");
  assert.equal(added.was, null);

  const removed = changeLine({ type: "item_removed", before: item(100_00), after: null }, money);
  assert.equal(removed.now, null);

  // Своя заявка: «точная → от» при той же сумме — тоже правка, и её видно.
  const priced = changeLine(
    { type: "item_changed", before: item(120_000_00), after: item(120_000_00, { price_from: true }) },
    money,
  );
  assert.equal(plain(priced.was), "120 000 ₽");
  assert.equal(plain(priced.now), "от 120 000 ₽");

  // Своя заявка: цена та же, а описание или файлы другие.
  const details = changeLine({ type: "item_details_changed", before: item(1_00), after: item(1_00) }, money);
  assert.equal(details.heading, "Диван Норд");
  assert.equal(details.now, "Изменились описание или файлы");

  const reward = changeLine(
    { type: "reward_changed", before: { kind: "percent", value: 3 }, after: { kind: "percent", value: 5 } },
    money,
  );
  assert.deepEqual(reward, { heading: "Вознаграждение вам", was: "3% от выручки", now: "5% от выручки" });

  const firstReward = changeLine(
    { type: "reward_changed", before: null, after: { kind: "percent", value: 5 } },
    money,
  );
  assert.equal(firstReward.was, "нет");

  const delivery = changeLine(
    { type: "delivery_terms_changed", before: "20 дней", after: "12 дней" },
    money,
  );
  assert.deepEqual(delivery, { heading: "Доставка", was: "20 дней", now: "12 дней" });

  const terms = changeLine({ type: "terms_changed", before: "а", after: "б" }, money);
  assert.deepEqual(terms, { heading: "Условия изменились", was: "а", now: "б" });

  const date = changeLine(
    { type: "delivery_date_changed", before: "2026-12-01", after: null },
    money,
    2026,
  );
  assert.deepEqual(date, { heading: "Срок поставки", was: "1 декабря", now: "не указан" });

  assert.equal(offerTermsText({ terms: " x ", delivery_terms: "y", service_terms: null, comment: null }), "x");
  assert.equal(
    offerTermsText({ terms: null, delivery_terms: "a", service_terms: "", comment: "c" }),
    "a\nc",
  );
  assert.equal(offerTermsText({ terms: null, delivery_terms: null, service_terms: null, comment: null }), null);

  const service = changeLine({ type: "service_terms_changed", before: null, after: "Сборка" }, money);
  assert.equal(service.heading, "Сервис");
  assert.equal(service.was, "Не указан");
});

test("заголовки ревизий", () => {
  assert.equal(revisionTitle("sent", true), "Компания отправила предложение");
  assert.equal(revisionTitle("sent", false), "Компания отправила предложение снова");
  assert.equal(revisionTitle("updated", false), "Предложение изменено");
  assert.equal(revisionTitle("withdrawn", false), "Компания сняла предложение");
});

test("agoLabel: сегодня, вчера, дни, дальше недели — число месяца", () => {
  const now = new Date(2026, 10, 7, 15, 0); // 7 ноября, локально
  assert.equal(agoLabel("2026-11-07T01:00:00Z", now), "сегодня");
  assert.equal(agoLabel("2026-11-06T23:30:00+03:00", now), "вчера");
  assert.equal(agoLabel("2026-11-05T10:00:00Z", now), "2 дня назад");
  assert.equal(agoLabel("2026-11-02T10:00:00Z", now), "5 дней назад");
  assert.equal(agoLabel("2026-10-20T10:00:00Z", now), "20 октября");
  assert.equal(agoLabel("2025-10-20T10:00:00Z", now), "20 октября 2025");
  assert.equal(agoLabel("мусор", now), "");
});

test("offerDates: когда пришло и, если правили, когда", () => {
  const now = new Date(2026, 10, 7, 15, 0);
  const base = { created_at: "2026-11-05T10:00:00Z", updated_at: "2026-11-05T10:00:00Z", changes_count: 0 };
  assert.deepEqual(offerDates(base, now), { arrived: "2 дня назад", changed: null });
  assert.deepEqual(
    offerDates({ ...base, updated_at: "2026-11-07T10:00:00Z", changes_count: 2 }, now),
    { arrived: "2 дня назад", changed: "сегодня" },
  );
});



test("проверка списка: ручной выбор неизменённой заявки сохраняется", () => {
  const input = { ...emptyDraft(1), text: "Шкаф", categoryId: 6, aiCategoryId: 7 };
  const result = reviewedDrafts([
    { text: "Шкаф", category_id: 6, category_name: "Мебель", companies_count: 2 },
  ], [input], 10);
  assert.equal(result[0].aiCategoryId, 7);
  assert.equal(requestInputs(result)[0].category_source, "designer");
  assert.equal(reviewFingerprint([input]), reviewFingerprint(result));
});

test("проверка списка: разделение мебели и света требует нового подтверждения", () => {
  const input = { ...emptyDraft(1), text: "Шкаф и бра", categoryId: 6 };
  const result = reviewedDrafts([
    { text: "Шкаф", category_id: 6, category_name: "Мебель", companies_count: 2 },
    { text: "Бра", category_id: 7, category_name: "Свет", companies_count: 3 },
  ], [input], 10);
  assert.notEqual(reviewFingerprint([input]), reviewFingerprint(result));
  assert.deepEqual(result.map((d) => d.categoryId), [6, 7]);
});

test("проверка списка устаревает после смены текста или категории", () => {
  const input = { ...emptyDraft(1), text: "Шкаф", categoryId: 6 };
  assert.notEqual(reviewFingerprint([input]), reviewFingerprint([{ ...input, text: "Шкаф и люстра" }]));
  assert.notEqual(reviewFingerprint([input]), reviewFingerprint([{ ...input, categoryId: 7 }]));
});

test("длинная заявка из запасного разбора не теряется и требует разделения", () => {
  const input = { ...emptyDraft(1), text: "я".repeat(501), categoryId: 6 };
  assert.match(requestsRefusal([input]), /Разделите длинную заявку/);
  assert.equal(input.text.length, 501);
});
