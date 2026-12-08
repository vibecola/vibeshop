/**
 * Инструкция по импорту каталога — тело страницы `/catalog-import/guide`.
 *
 * Готовая разметка строкой, по тому же правилу, что и документы в
 * `content/legal/`: длинный документ с таблицей полей, скриншотами шаблона и
 * списком частых вопросов. Переписывание её в JSX ничего не улучшает, а шанс
 * тихо поменять инструкцию, по которой человек заполняет файл, даёт на каждой
 * строке.
 *
 * Правки вносить ЗДЕСЬ: страница живёт в этом сервисе, старый шаблон
 * `companies/catalog_import_guide.html` остаётся только путём отката.
 *
 * ПОРЯДОК РАЗДЕЛОВ — ПУТЬ ТОВАРА, А НЕ ПОРЯДОК ДЕЙСТВИЙ.
 *
 * Прежняя версия отвечала на вопрос «как загрузить файл» и вся была про файл.
 * Пульт (`components/catalog-import/ImportDashboard`) устроен вокруг другого
 * вопроса: «товары загрузились, почему их не видно». Ответ на него чаще всего
 * не «файл плохой», а «папка выгрузки ещё ждёт полки», и слова «очередь
 * категорий» в старой инструкции не было вовсе. Поэтому документ идёт по пути
 * товара: приехал → лёг на полку → стал виден покупателям, а два способа
 * загрузки стоят первым шагом этого пути, а не темой всего текста.
 *
 * СЛОВА БЕРУТСЯ ИЗ ИНТЕРФЕЙСА, А НЕ СОЧИНЯЮТСЯ РЯДОМ.
 *
 * «Добавить товары», «По ссылке на выгрузку магазина», «Готово к обновлению»,
 * «Уже в каталоге», «Ждут ответа», «Разобрано», «Разложить по полкам» — это
 * ровно те строки, что стоят на экранах. Разойдясь, инструкция и экран сделали
 * бы из одной кнопки две, и человек искал бы вторую.
 *
 * СКРИНШОТЫ ОСТАЛИСЬ ТОЛЬКО У ШАБЛОНА.
 *
 * Снимки интерфейса (шапка, мастер, «Готово к обновлению», история) удалены:
 * они устаревали с каждой правкой экрана и к моменту перестройки пульта врали
 * все восемь. Устройство экранов объясняется словами и блоками вёрстки, и
 * теперь документ стареет только вместе с формулировками, которые в нём же и
 * лежат. Снимки листа «Товары» остались: шаблон XLSX не менялся.
 *
 * Единственная подстановка — версия ассета у скриншотов: `assetQuery()` живёт
 * на сервере, и вызвать его в клиенте нельзя (разметка разошлась бы с
 * серверной ровно тогда, когда кэш-бастинг включён). Поэтому строка собирается
 * функцией, а не лежит константой.
 *
 * Оглавление, плавная прокрутка и лайтбокс — `GuideBehaviour`: инлайновый
 * скрипт из RSC-ответа при клиентском переходе не выполняется, и с ним
 * страница работала бы только после полной перезагрузки.
 */

export function guideHtml(asset: string): string {
  return `<style>
    /* плавная прокрутка задаётся на main через JS в GuideBehaviour */

    /* ToC active state */
    .toc-link.is-active { color:#137fec; font-weight:700; }
    .toc-link.is-active::before { opacity:1; transform: scaleY(1); }
    .toc-link::before {
        content:''; position:absolute; left:-13px; top:3px; bottom:3px; width:3px;
        border-radius:3px; background:#137fec; opacity:0; transform: scaleY(0.3);
        transition: all .2s ease;
    }

    .guide-lead { color:#3b4754; }

    /* faq disclosure */
    .guide-faq > summary { list-style:none; cursor:pointer; }
    .guide-faq > summary::-webkit-details-marker { display:none; }
    .guide-faq[open] .faq-chevron { transform: rotate(180deg); }
    .faq-chevron { transition: transform .2s ease; }

    /* table zebra */
    .field-table tbody tr:nth-child(even) { background:#fbfcfd; }
    .field-table tbody tr:hover { background:#f1f6fe; }

    /* Скриншоты — это статичные иллюстрации, а не живой интерфейс.
       Раньше «карточная» тень + белый фон + строка-тулбар делали их похожими
       на интерактивную панель. Рамка работает паспарту: серая подложка,
       без тени-кнопки, подпись-строка без вида тулбара, картинка «лежит» на мате. */
    #guide-content figure > div {
        box-shadow: none;
        background: #eef2f6;
        border-color: #e2e8f0;
    }
    /* строка-подпись над скриншотом не выглядит как панель окна */
    #guide-content figure > div > div:first-child {
        background: transparent;
        border-bottom: 0;
        padding-bottom: 0;
    }
    /* картинка лежит на подложке с отступом-паспарту */
    #guide-content figure > div > img {
        margin: 12px 14px 14px;
        border-radius: 10px;
        border: 1px solid #e2e8f0;
        display: block;
        width: calc(100% - 28px);
        background: #fff;
        box-shadow: 0 1px 2px rgba(15,23,42,.06);
        cursor: zoom-in;
        transition: filter .15s ease;
    }
    #guide-content figure > div > img:hover { filter: brightness(.97); }

    /* лайтбокс: увеличение скриншота по клику */
    .lightbox {
        position: fixed; inset: 0; z-index: 100;
        display: flex; align-items: center; justify-content: center;
        padding: 24px;
        background: rgba(15,23,42,.82); backdrop-filter: blur(2px);
        opacity: 0; visibility: hidden; transition: opacity .2s ease;
        cursor: zoom-out;
    }
    .lightbox.is-open { opacity: 1; visibility: visible; }
    .lightbox img {
        max-width: 100%; max-height: 100%;
        border-radius: 12px; box-shadow: 0 20px 60px rgba(0,0,0,.5);
        touch-action: none; user-select: none; -webkit-user-drag: none;
        transform-origin: center center;
    }
    .lightbox__close {
        position: absolute; top: 18px; right: 22px;
        display: flex; align-items: center; justify-content: center;
        width: 44px; height: 44px; border: 0; border-radius: 9999px;
        background: rgba(255,255,255,.12); color: #fff; cursor: pointer;
        transition: background .15s ease;
    }
    .lightbox__close:hover { background: rgba(255,255,255,.24); }
</style>

<div class="mx-auto w-full max-w-[1240px] px-4 sm:px-6 lg:px-8">

    <div class="flex flex-col gap-3 border-b border-neutral-border py-5 sm:flex-row sm:items-center">
        <div class="flex min-w-0 items-center gap-2 text-sm">
            <a href="/catalog-import" class="font-bold text-neutral-text-secondary transition-colors hover:text-neutral-text">Импорт каталога</a>
            <span class="material-symbols-outlined text-neutral-text-secondary/60" style="font-size:18px">chevron_right</span>
            <span class="truncate font-bold text-neutral-text">Инструкция</span>
        </div>
        <div class="flex flex-wrap items-center gap-2 sm:ml-auto">
            <a href="/static/templates/catalog-import-template.xlsx" download
               class="inline-flex items-center justify-center gap-2 rounded-lg border border-neutral-border bg-white px-3.5 h-10 text-sm font-bold text-neutral-text shadow-sm transition-all hover:bg-gray-50 active:scale-[0.98]">
                <span class="material-symbols-outlined" style="font-size:20px">download</span>
                Шаблон XLSX
            </a>
            <a href="/catalog-import"
               class="inline-flex items-center justify-center gap-2 rounded-lg bg-primary px-4 h-10 text-sm font-bold text-white shadow-sm transition-all hover:bg-primary-dark active:scale-[0.98]">
                <span class="material-symbols-outlined" style="font-size:20px">upload_file</span>
                К импорту
            </a>
        </div>
    </div>

    <div class="flex gap-10">

        <aside class="hidden lg:block w-60 shrink-0">
            <nav class="sticky top-6 py-10">
                <p class="px-0.5 pb-3 text-[11px] font-bold uppercase tracking-wider text-neutral-text-secondary">Содержание</p>
                <ul class="relative flex flex-col gap-0.5 border-l border-neutral-border pl-3.5">
                    <li><a class="toc-link relative block py-1.5 text-sm text-neutral-text-secondary transition-colors hover:text-neutral-text" href="#intro">Путь товара</a></li>
                    <li><a class="toc-link relative block py-1.5 text-sm text-neutral-text-secondary transition-colors hover:text-neutral-text" href="#dashboard">Экран импорта</a></li>
                    <li><a class="toc-link relative block py-1.5 text-sm text-neutral-text-secondary transition-colors hover:text-neutral-text" href="#link">Способ 1: по ссылке</a></li>
                    <li><a class="toc-link relative block py-1.5 text-sm text-neutral-text-secondary transition-colors hover:text-neutral-text" href="#file">Способ 2: таблицей</a></li>
                    <li><a class="toc-link relative block py-1.5 pl-3 text-sm text-neutral-text-secondary transition-colors hover:text-neutral-text" href="#step-1">Шаг 1. Шаблон</a></li>
                    <li><a class="toc-link relative block py-1.5 pl-3 text-sm text-neutral-text-secondary transition-colors hover:text-neutral-text" href="#step-2">Шаг 2. Заполнить</a></li>
                    <li><a class="toc-link relative block py-1.5 pl-6 text-sm text-neutral-text-secondary transition-colors hover:text-neutral-text" href="#fields">Все поля шаблона</a></li>
                    <li><a class="toc-link relative block py-1.5 pl-3 text-sm text-neutral-text-secondary transition-colors hover:text-neutral-text" href="#step-3">Шаг 3. Загрузить</a></li>
                    <li><a class="toc-link relative block py-1.5 pl-3 text-sm text-neutral-text-secondary transition-colors hover:text-neutral-text" href="#step-4">Шаг 4. Подтвердить</a></li>
                    <li><a class="toc-link relative block py-1.5 text-sm text-neutral-text-secondary transition-colors hover:text-neutral-text" href="#shelves">Куда положить товары</a></li>
                    <li><a class="toc-link relative block py-1.5 text-sm text-neutral-text-secondary transition-colors hover:text-neutral-text" href="#after">После загрузки</a></li>
                    <li><a class="toc-link relative block py-1.5 text-sm text-neutral-text-secondary transition-colors hover:text-neutral-text" href="#export">Выгрузка каталога</a></li>
                    <li><a class="toc-link relative block py-1.5 text-sm text-neutral-text-secondary transition-colors hover:text-neutral-text" href="#faq">Частые вопросы</a></li>
                </ul>
            </nav>
        </aside>

        <main id="guide-content" class="min-w-0 flex-1 py-10 max-w-[860px]">

            <section id="intro" class="scroll-mt-6">
                <p class="inline-flex items-center gap-2 rounded-full bg-primary/10 px-3 py-1 text-xs font-bold uppercase tracking-wide text-primary">
                    <span class="material-symbols-outlined" style="font-size:16px">menu_book</span>
                    Инструкция
                </p>
                <h1 class="mt-4 text-4xl font-bold leading-tight tracking-tight text-neutral-text sm:text-[40px]">
                    Как загрузить товары
                </h1>
                <p class="guide-lead mt-4 max-w-2xl text-lg leading-relaxed">
                    Путь у товара один, и в нём три шага. Сначала он приезжает к нам:
                    по ссылке с вашего сайта или таблицей Excel. Потом ложится на полку
                    каталога. И только после этого его видят покупатели.
                </p>
                <p class="guide-lead mt-3 max-w-2xl leading-relaxed">
                    Шаги идут именно в таком порядке, и пропустить второй нельзя.
                    Если товары загрузились, а на витрине их нет, почти всегда дело в нём.
                </p>

                <ol class="mt-8 grid grid-cols-1 gap-3 sm:grid-cols-3">
                    <li class="rounded-xl border border-neutral-border bg-white px-4 py-4 shadow-sm">
                        <span class="flex size-10 items-center justify-center rounded-xl bg-primary/10 text-primary">
                            <span class="material-symbols-outlined" style="font-size:22px">download</span>
                        </span>
                        <p class="mt-3 text-[11px] font-bold uppercase tracking-wide text-neutral-text-secondary">Шаг 1</p>
                        <p class="text-sm font-bold text-neutral-text">Товары приехали к нам</p>
                        <p class="mt-1 text-xs leading-relaxed text-neutral-text-secondary">
                            По ссылке на выгрузку магазина или таблицей по нашему шаблону.
                        </p>
                    </li>
                    <li class="rounded-xl border border-neutral-border bg-white px-4 py-4 shadow-sm">
                        <span class="flex size-10 items-center justify-center rounded-xl bg-primary/10 text-primary">
                            <span class="material-symbols-outlined" style="font-size:22px">category</span>
                        </span>
                        <p class="mt-3 text-[11px] font-bold uppercase tracking-wide text-neutral-text-secondary">Шаг 2</p>
                        <p class="text-sm font-bold text-neutral-text">Товары легли на полку</p>
                        <p class="mt-1 text-xs leading-relaxed text-neutral-text-secondary">
                            Вы говорите, какой полке нашего каталога отвечает ваша папка.
                        </p>
                    </li>
                    <li class="rounded-xl border border-neutral-border bg-white px-4 py-4 shadow-sm">
                        <span class="flex size-10 items-center justify-center rounded-xl bg-emerald-50 text-emerald-600">
                            <span class="material-symbols-outlined" style="font-size:22px">storefront</span>
                        </span>
                        <p class="mt-3 text-[11px] font-bold uppercase tracking-wide text-neutral-text-secondary">Шаг 3</p>
                        <p class="text-sm font-bold text-neutral-text">Товары видят покупатели</p>
                        <p class="mt-1 text-xs leading-relaxed text-neutral-text-secondary">
                            Товар на витрине и находится поиском. Дальше он обновляется сам.
                        </p>
                    </li>
                </ol>

                <div class="mt-6 flex items-start gap-3 rounded-xl border border-sky-200 bg-sky-50/60 px-4 py-4">
                    <span class="material-symbols-outlined shrink-0 text-primary" style="font-size:24px">info</span>
                    <div>
                        <p class="text-sm font-bold text-neutral-text">Самая частая жалоба и её причина</p>
                        <p class="mt-1 text-sm leading-relaxed text-neutral-text">
                            «Загрузил, а товаров нет». Обычно это значит, что второй шаг не сделан:
                            файл прочитан, товары в каталоге, а на какую полку их класть, мы ещё не знаем.
                            Это не ошибка и чинится за минуту. Про второй шаг есть отдельный раздел:
                            <a href="#shelves" class="font-bold text-primary hover:underline">«Куда положить товары»</a>.
                        </p>
                    </div>
                </div>
            </section>

            <section id="dashboard" class="mt-16 scroll-mt-6 border-t border-neutral-border pt-12">
                <div class="flex items-center gap-3">
                    <span class="flex size-9 items-center justify-center rounded-full bg-primary text-white"><span class="material-symbols-outlined" style="font-size:20px">dashboard</span></span>
                    <h2 class="text-2xl font-bold tracking-tight text-neutral-text">Экран импорта: что он вам говорит</h2>
                </div>
                <p class="guide-lead mt-3 max-w-2xl leading-relaxed">
                    Страница <b class="text-neutral-text">«Импорт каталога»</b> начинается не с загрузки,
                    а с ответа на вопрос «что у меня сейчас на витрине». Загрузка нужна раз в месяц,
                    а состояние каталога вы смотрите каждый день.
                </p>

                <div class="mt-6 rounded-xl border border-neutral-border bg-white p-5 shadow-sm">
                    <p class="text-sm font-bold text-neutral-text">Три кнопки в шапке</p>
                    <ul class="mt-3 flex flex-col gap-2.5 text-sm leading-relaxed text-neutral-text-secondary">
                        <li class="flex items-start gap-2.5">
                            <span class="material-symbols-outlined mt-0.5 shrink-0 text-primary" style="font-size:20px">add</span>
                            <span><b class="text-neutral-text">«Добавить товары»</b> открывает выбор из двух способов:
                            ссылкой или таблицей. Это единственная кнопка, с которой начинается любая загрузка.</span>
                        </li>
                        <li class="flex items-start gap-2.5">
                            <span class="material-symbols-outlined mt-0.5 shrink-0 text-neutral-text-secondary" style="font-size:20px">download</span>
                            <span><b class="text-neutral-text">«Выгрузить»</b> скачивает ваш каталог файлом того же
                            шаблона. Она появляется после первой загрузки, любой: и по ссылке, и таблицей.
                            Товары, загруженные таблицей, выгружаются так же.</span>
                        </li>
                        <li class="flex items-start gap-2.5">
                            <span class="material-symbols-outlined mt-0.5 shrink-0 text-neutral-text-secondary" style="font-size:20px">menu_book</span>
                            <span><b class="text-neutral-text">«Инструкция»</b> ведёт сюда. На телефоне её в шапке нет:
                            она лежит внутри выбора способа, строкой «Подробная инструкция».</span>
                        </li>
                    </ul>
                </div>

                <h3 class="mt-8 text-lg font-bold text-neutral-text">Три числа наверху</h3>
                <p class="mt-2 max-w-2xl text-sm leading-relaxed text-neutral-text-secondary">
                    Они считаются из разных мест и отвечают на разные вопросы. Совпадать они не обязаны.
                </p>

                <div class="mt-4 grid gap-3 sm:grid-cols-3">
                    <div class="rounded-xl border border-neutral-border bg-white px-4 py-4 shadow-sm">
                        <p class="text-[11px] font-bold uppercase tracking-wide text-neutral-text-secondary">На витрине</p>
                        <p class="mt-1 text-sm font-bold text-neutral-text">Сколько товаров в каталоге</p>
                        <p class="mt-1.5 text-xs leading-relaxed text-neutral-text-secondary">
                            Это то же число, что на странице «Товары». Не путайте со строками
                            последней загрузки: если источников два, числа разойдутся, и оба будут верны.
                        </p>
                    </div>
                    <div class="rounded-xl border border-neutral-border bg-white px-4 py-4 shadow-sm">
                        <p class="text-[11px] font-bold uppercase tracking-wide text-neutral-text-secondary">Обновлено</p>
                        <p class="mt-1 text-sm font-bold text-neutral-text">Когда и откуда пришло</p>
                        <p class="mt-1.5 text-xs leading-relaxed text-neutral-text-secondary">
                            Время последнего удачного прогона и имя источника, который его сделал.
                            Пока ничего не грузили, здесь стоит «Ещё не обновлялось».
                        </p>
                    </div>
                    <div class="rounded-xl border border-neutral-border bg-white px-4 py-4 shadow-sm">
                        <p class="text-[11px] font-bold uppercase tracking-wide text-neutral-text-secondary">Не загрузилось</p>
                        <p class="mt-1 text-sm font-bold text-neutral-text">Сколько товаров не доехало</p>
                        <p class="mt-1.5 text-xs leading-relaxed text-neutral-text-secondary">
                            Считается по всем источникам сразу, а не по последнему. Под числом стоит
                            самая частая причина, а нажатие открывает разбор со списком товаров.
                        </p>
                    </div>
                </div>

                <div class="mt-5 flex items-start gap-3 rounded-xl border-2 border-primary/25 bg-primary/[0.04] px-4 py-4">
                    <span class="material-symbols-outlined shrink-0 text-primary" style="font-size:24px">remove</span>
                    <div>
                        <p class="text-sm font-bold text-neutral-text">Прочерк вместо числа значит «не знаем», а не «ноль»</p>
                        <p class="mt-1 text-sm leading-relaxed text-neutral-text-secondary">
                            Если посчитать не удалось, мы ставим прочерк и пишем об этом словами.
                            Ноль на этом месте отправил бы вас искать пропажу, которой нет.
                            Это правило работает на всех наших экранах с числами.
                        </p>
                    </div>
                </div>

                <h3 class="mt-10 text-lg font-bold text-neutral-text">Цветные карточки под числами</h3>
                <p class="mt-2 max-w-2xl text-sm leading-relaxed text-neutral-text-secondary">
                    Они появляются, только когда есть о чём сказать. Цвет здесь несёт смысл,
                    поэтому вот что он значит.
                </p>

                <div class="mt-4 flex flex-col gap-3">
                    <div class="flex items-start gap-3 rounded-xl border border-sky-200 bg-sky-50/60 px-4 py-4">
                        <span class="material-symbols-outlined shrink-0 text-primary" style="font-size:24px">folder_open</span>
                        <div>
                            <p class="text-sm font-bold text-neutral-text">Синяя: «папки из вашей выгрузки ждут ответа»</p>
                            <p class="mt-1 text-sm leading-relaxed text-neutral-text">
                                Синий значит «не ошибка, вопрос к вам». Товары уже в каталоге,
                                но на витрине их нет: мы не знаем полку. Карточка ведёт на экран
                                <b>«Куда положить товары»</b>.
                            </p>
                        </div>
                    </div>
                    <div class="flex items-start gap-3 rounded-xl border border-amber-200 bg-amber-50/60 px-4 py-4">
                        <span class="material-symbols-outlined shrink-0 text-amber-600" style="font-size:24px">inventory_2</span>
                        <div>
                            <p class="text-sm font-bold text-neutral-text">Жёлтая: «товары лежат в общих разделах»</p>
                            <p class="mt-1 text-sm leading-relaxed text-neutral-text">
                                Жёлтый значит «на витрине, но не там, где ищут».
                                Наш каталог устроен деревом. «Мебель» это <b>раздел</b>, он только
                                хранит в себе другие. «Диваны» внутри него это <b>полка</b>, и товары
                                лежат на полках. Покупатель ходит по полкам.
                            </p>
                            <p class="mt-2 text-sm leading-relaxed text-neutral-text">
                                Если ваша папка называется общо («Декор», «Мебель»), одной полки для неё
                                нет, и товары остаются в разделе. Карточка открывает экран, где их
                                раскладывают по полкам. Для многих полка уже подобрана, её остаётся
                                подтвердить.
                            </p>
                        </div>
                    </div>
                    <div class="flex items-start gap-3 rounded-xl border border-rose-200 bg-rose-50/60 px-4 py-4">
                        <span class="material-symbols-outlined shrink-0 text-rose-600" style="font-size:24px">error</span>
                        <div>
                            <p class="text-sm font-bold text-neutral-text">Розовая: что-то не доехало</p>
                            <p class="mt-1 text-sm leading-relaxed text-neutral-text">
                                Розовый значит «товары потеряны, их надо чинить в выгрузке».
                                Строка «Посмотреть, какие» открывает разбор с артикулами и причинами.
                            </p>
                        </div>
                    </div>
                </div>

            </section>

            <section id="link" class="mt-16 scroll-mt-6 border-t border-neutral-border pt-12">
                <div class="flex items-center gap-3">
                    <span class="flex size-9 items-center justify-center rounded-full bg-primary text-white"><span class="material-symbols-outlined" style="font-size:20px">link</span></span>
                    <h2 class="text-2xl font-bold tracking-tight text-neutral-text">Способ 1: по ссылке</h2>
                </div>
                <p class="guide-lead mt-3 max-w-2xl leading-relaxed">
                    Подходит, если у магазина уже есть выгрузка. Мы будем ходить по ссылке сами
                    и обновлять товары по расписанию. Это единственный способ, при котором
                    каталог держится свежим без вашего участия.
                </p>
                <p class="guide-lead mt-3 max-w-2xl leading-relaxed">
                    Нажмите <b class="text-neutral-text">«Добавить товары»</b>, затем
                    <b class="text-neutral-text">«По ссылке на выгрузку магазина»</b>.
                    Нужен адрес <b class="text-neutral-text">файла выгрузки</b>, а не страницы сайта.
                </p>

                <div class="mt-6 grid gap-3 sm:grid-cols-2">
                    <div class="rounded-xl border border-neutral-border bg-white p-5 shadow-sm">
                        <p class="text-sm font-bold text-neutral-text">Магазин на Tilda</p>
                        <p class="mt-2 text-sm leading-relaxed text-neutral-text-secondary">
                            Откройте страницу каталога на своём сайте, нажмите <b class="text-neutral-text">F12</b>
                            и вкладку <b class="text-neutral-text">Network</b>. Обновите страницу и найдите запрос
                            со словом <b class="text-neutral-text">getproductslist</b>. Скопируйте его адрес целиком,
                            вместе со всем, что идёт после знака вопроса.
                        </p>
                        <p class="mt-2 text-sm leading-relaxed text-neutral-text-secondary">
                            Сложно? Напишите в поддержку адрес вашего сайта: мы найдём ссылку сами.
                        </p>
                    </div>
                    <div class="rounded-xl border border-neutral-border bg-white p-5 shadow-sm">
                        <p class="text-sm font-bold text-neutral-text">Выгрузка YML</p>
                        <p class="mt-2 text-sm leading-relaxed text-neutral-text-secondary">
                            Это файл для Яндекс.Маркета, его умеют делать почти все движки магазинов:
                            InSales, Битрикс, OpenCart, Shop-Script и другие. В админке магазина найдите
                            раздел про экспорт или Яндекс.Маркет и скопируйте адрес файла.
                            Обычно он заканчивается на <b class="text-neutral-text">.yml</b> или <b class="text-neutral-text">.xml</b>.
                        </p>
                        <p class="mt-2 text-sm leading-relaxed text-neutral-text-secondary">
                            Файл должен открываться в браузере без пароля.
                        </p>
                    </div>
                </div>

                <div class="mt-5 flex items-start gap-3 rounded-xl border border-sky-200 bg-sky-50/60 px-4 py-3.5">
                    <span class="material-symbols-outlined shrink-0 text-primary" style="font-size:22px">info</span>
                    <p class="text-sm leading-relaxed text-neutral-text">
                        <b>1С, Google Диск или другой формат.</b> Вставьте ссылку так же: мы посмотрим, что по ней лежит,
                        и сразу скажем, читаем мы такую выгрузку или нет. Если не читаем,
                        товары можно загрузить таблицей.
                    </p>
                </div>

                <h3 class="mt-10 text-lg font-bold text-neutral-text">Что происходит, пока вы вставляете ссылку</h3>
                <p class="mt-2 max-w-2xl text-sm leading-relaxed text-neutral-text-secondary">
                    Форма не ждёт нажатия. Через полсекунды после вставки под полем появляется ответ.
                </p>

                <ol class="mt-4 flex flex-col gap-2.5">
                    <li class="flex items-start gap-3 rounded-xl border border-neutral-border bg-white px-4 py-3.5 shadow-sm">
                        <span class="flex size-7 shrink-0 items-center justify-center rounded-full bg-primary/10 text-xs font-bold text-primary">1</span>
                        <p class="text-sm leading-relaxed text-neutral-text-secondary">
                            <b class="text-neutral-text">«Смотрим, что по ссылке…»</b> Мы читаем первые килобайты файла,
                            чтобы понять формат. Это быстро и ничего не сохраняет.
                        </p>
                    </li>
                    <li class="flex items-start gap-3 rounded-xl border border-neutral-border bg-white px-4 py-3.5 shadow-sm">
                        <span class="flex size-7 shrink-0 items-center justify-center rounded-full bg-primary/10 text-xs font-bold text-primary">2</span>
                        <p class="text-sm leading-relaxed text-neutral-text-secondary">
                            <b class="text-neutral-text">«Узнали формат»</b> и его название. Теперь источник можно сохранить.
                            Пока формат не узнан, кнопка внизу говорит «Проверить ссылку»: сохранять нечего.
                        </p>
                    </li>
                    <li class="flex items-start gap-3 rounded-xl border border-neutral-border bg-white px-4 py-3.5 shadow-sm">
                        <span class="flex size-7 shrink-0 items-center justify-center rounded-full bg-primary/10 text-xs font-bold text-primary">3</span>
                        <p class="text-sm leading-relaxed text-neutral-text-secondary">
                            <b class="text-neutral-text">«Посчитать товары»</b> по желанию. Эта проверка качает выгрузку
                            целиком и разбирает её: до полуминуты. Без неё тоже можно сохранить.
                        </p>
                    </li>
                </ol>

                <p class="mt-4 max-w-2xl text-sm leading-relaxed text-neutral-text-secondary">
                    Про недоступную ссылку автоматическая проверка молчит: вы можете ещё дописывать адрес.
                    Скажет кнопка, когда вы её нажмёте.
                </p>

                <h3 class="mt-10 text-lg font-bold text-neutral-text">Расписание и галочка удаления</h3>
                <p class="mt-2 max-w-2xl text-sm leading-relaxed text-neutral-text-secondary">
                    Оба поля появляются после того, как формат узнан.
                    <b class="text-neutral-text">«Как часто проверять»</b> задаёт ритм: каждые 6 или 12 часов,
                    раз в сутки, раз в трое суток или только по кнопке. Первую загрузку мы начинаем сами,
                    сразу после сохранения.
                </p>

                <div class="mt-5 rounded-xl border-2 border-rose-200 bg-rose-50/50 p-5">
                    <div class="flex items-start gap-3">
                        <span class="material-symbols-outlined shrink-0 text-rose-600" style="font-size:24px">warning</span>
                        <div>
                            <p class="text-sm font-bold text-rose-900">«Удалять товары, пропавшие из выгрузки»</p>
                            <p class="mt-1 text-sm leading-relaxed text-rose-900/90">
                                Включайте только если по этой ссылке лежит <b>весь</b> ваш каталог.
                                Если это выгрузка одной категории, выключите: остальные товары
                                исчезнут с витрины на первой же синхронизации.
                            </p>
                            <p class="mt-2 text-sm leading-relaxed text-rose-900/90">
                                У первого источника галочка включена, у второго и следующих выключена.
                                Так сделано не из осторожности. Компания, заведшая девять ссылок
                                по одной на категорию, каждая с этой галочкой, получила девять
                                синхронизаций, которые удаляли товары друг друга.
                            </p>
                        </div>
                    </div>
                </div>

                <div class="mt-5 flex items-start gap-3 rounded-xl border border-amber-200 bg-amber-50/60 px-4 py-3.5">
                    <span class="material-symbols-outlined shrink-0 text-amber-600" style="font-size:22px">rule</span>
                    <p class="text-sm leading-relaxed text-amber-900">
                        <b>Один магазин, один источник.</b> Несколько ссылок на один и тот же каталог
                        начинают удалять товары друг друга. Если нужно разделить выгрузку,
                        напишите в поддержку: мы настроим правило разбора на одной ссылке.
                    </p>
                </div>
            </section>

            <section id="file" class="mt-16 scroll-mt-6 border-t border-neutral-border pt-12">
                <div class="flex items-center gap-3">
                    <span class="flex size-9 items-center justify-center rounded-full bg-primary text-white"><span class="material-symbols-outlined" style="font-size:20px">table_chart</span></span>
                    <h2 class="text-2xl font-bold tracking-tight text-neutral-text">Способ 2: таблицей</h2>
                </div>
                <p class="guide-lead mt-3 max-w-2xl leading-relaxed">
                    Подходит всем: выгрузка для этого не нужна. Вы скачиваете готовый шаблон,
                    заполняете его своими товарами и загружаете назад. Обновлять придётся вручную,
                    тем же способом.
                </p>
                <p class="guide-lead mt-3 max-w-2xl leading-relaxed">
                    Нажмите <b class="text-neutral-text">«Добавить товары»</b>, затем
                    <b class="text-neutral-text">«Таблицей Excel по нашему шаблону»</b>.
                    Та же кнопка есть внизу списка источников: <b class="text-neutral-text">«Загрузить файлом»</b>.
                </p>

                <ol class="mt-8 grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
                    <li class="relative flex items-center gap-3 rounded-xl border border-neutral-border bg-white px-4 py-3.5 shadow-sm">
                        <span class="flex size-10 shrink-0 items-center justify-center rounded-xl bg-primary/10 text-primary">
                            <span class="material-symbols-outlined" style="font-size:22px">download</span>
                        </span>
                        <div class="min-w-0">
                            <p class="text-[11px] font-bold uppercase tracking-wide text-neutral-text-secondary">Шаг 1</p>
                            <p class="text-sm font-bold text-neutral-text">Скачайте шаблон</p>
                        </div>
                        <span class="material-symbols-outlined absolute -right-3 top-1/2 hidden -translate-y-1/2 text-neutral-border lg:block" style="font-size:22px;z-index:1">chevron_right</span>
                    </li>
                    <li class="relative flex items-center gap-3 rounded-xl border border-neutral-border bg-white px-4 py-3.5 shadow-sm">
                        <span class="flex size-10 shrink-0 items-center justify-center rounded-xl bg-primary/10 text-primary">
                            <span class="material-symbols-outlined" style="font-size:22px">edit_note</span>
                        </span>
                        <div class="min-w-0">
                            <p class="text-[11px] font-bold uppercase tracking-wide text-neutral-text-secondary">Шаг 2</p>
                            <p class="text-sm font-bold text-neutral-text">Заполните файл</p>
                        </div>
                        <span class="material-symbols-outlined absolute -right-3 top-1/2 hidden -translate-y-1/2 text-neutral-border lg:block" style="font-size:22px;z-index:1">chevron_right</span>
                    </li>
                    <li class="relative flex items-center gap-3 rounded-xl border border-neutral-border bg-white px-4 py-3.5 shadow-sm">
                        <span class="flex size-10 shrink-0 items-center justify-center rounded-xl bg-primary/10 text-primary">
                            <span class="material-symbols-outlined" style="font-size:22px">cloud_upload</span>
                        </span>
                        <div class="min-w-0">
                            <p class="text-[11px] font-bold uppercase tracking-wide text-neutral-text-secondary">Шаг 3</p>
                            <p class="text-sm font-bold text-neutral-text">Загрузите файл</p>
                        </div>
                        <span class="material-symbols-outlined absolute -right-3 top-1/2 hidden -translate-y-1/2 text-neutral-border lg:block" style="font-size:22px;z-index:1">chevron_right</span>
                    </li>
                    <li class="relative flex items-center gap-3 rounded-xl border border-neutral-border bg-white px-4 py-3.5 shadow-sm">
                        <span class="flex size-10 shrink-0 items-center justify-center rounded-xl bg-emerald-50 text-emerald-600">
                            <span class="material-symbols-outlined" style="font-size:22px">check_circle</span>
                        </span>
                        <div class="min-w-0">
                            <p class="text-[11px] font-bold uppercase tracking-wide text-neutral-text-secondary">Шаг 4</p>
                            <p class="text-sm font-bold text-neutral-text">Подтвердите</p>
                        </div>
                    </li>
                </ol>

                <div class="mt-5 flex items-start gap-3 rounded-xl border border-emerald-200 bg-emerald-50/50 px-4 py-3.5">
                    <span class="material-symbols-outlined shrink-0 text-emerald-600" style="font-size:22px">shield</span>
                    <p class="text-sm leading-relaxed text-emerald-900">
                        <b>Каталог не меняется, пока вы не подтвердите.</b> Сначала мы читаем файл
                        и показываем, что появится, обновится или удалится. Применение это отдельное
                        нажатие. Окно можно закрыть в любой момент: работа продолжится в фоне.
                    </p>
                </div>
            </section>

            <section id="step-1" class="mt-16 scroll-mt-6 border-t border-neutral-border pt-12">
                <div class="flex items-center gap-3">
                    <span class="flex size-9 items-center justify-center rounded-full bg-primary text-base font-bold text-white">1</span>
                    <h2 class="text-2xl font-bold tracking-tight text-neutral-text">Скачайте шаблон</h2>
                </div>
                <p class="guide-lead mt-3 max-w-2xl leading-relaxed">
                    Нажмите <b class="text-neutral-text">«Шаблон XLSX»</b> вверху этой страницы:
                    скачается готовый файл с правильными колонками. Та же кнопка стоит в мастере
                    загрузки, на первом шаге.
                    Заполнять его можно чем угодно: <b class="text-neutral-text">Excel</b>,
                    <b class="text-neutral-text">Google&nbsp;Таблицы</b> или выгрузка из <b class="text-neutral-text">1С</b>.
                </p>

                <div class="mt-6 rounded-xl border border-neutral-border bg-white p-5 shadow-sm">
                    <p class="mb-3 text-sm font-bold text-neutral-text">Что внутри шаблона: два листа</p>
                    <div class="grid gap-3 sm:grid-cols-2">
                        <div class="flex items-start gap-3 rounded-lg border border-neutral-border bg-slate-50/60 px-4 py-3">
                            <span class="material-symbols-outlined shrink-0 text-neutral-text-secondary" style="font-size:22px">lock</span>
                            <div>
                                <p class="text-sm font-bold text-neutral-text">Лист «Инструкция»</p>
                                <p class="mt-0.5 text-xs leading-relaxed text-neutral-text-secondary">
                                    Защищённая памятка со скрытой меткой «Версия шаблона». По ней система понимает, что это её файл.
                                    <b class="text-neutral-text">Не удаляйте этот лист.</b>
                                </p>
                            </div>
                        </div>
                        <div class="flex items-start gap-3 rounded-lg border border-neutral-border bg-slate-50/60 px-4 py-3">
                            <span class="material-symbols-outlined shrink-0 text-primary" style="font-size:22px">table_rows</span>
                            <div>
                                <p class="text-sm font-bold text-neutral-text">Лист «Товары»</p>
                                <p class="mt-0.5 text-xs leading-relaxed text-neutral-text-secondary">
                                    Главный лист. <b class="text-neutral-text">Одна строка это один товар.</b> Сюда вписываете весь каталог.
                                </p>
                            </div>
                        </div>
                    </div>
                </div>

                <div class="mt-5 flex items-start gap-3 rounded-xl border border-sky-200 bg-sky-50/60 px-4 py-3.5">
                    <span class="material-symbols-outlined shrink-0 text-primary" style="font-size:22px">lightbulb</span>
                    <p class="text-sm leading-relaxed text-neutral-text">
                        <b>Каталог у вас уже есть?</b> Не заполняйте шаблон с нуля.
                        Нажмите <b>«Выгрузить»</b> на странице импорта: мы соберём ваши товары
                        в файл того же формата. Поправьте его и загрузите обратно.
                        Подробнее в разделе <a href="#export" class="font-bold text-primary hover:underline">«Выгрузка каталога»</a>.
                    </p>
                </div>
            </section>

            <section id="step-2" class="mt-16 scroll-mt-6 border-t border-neutral-border pt-12">
                <div class="flex items-center gap-3">
                    <span class="flex size-9 items-center justify-center rounded-full bg-primary text-base font-bold text-white">2</span>
                    <h2 class="text-2xl font-bold tracking-tight text-neutral-text">Заполните файл</h2>
                </div>
                <p class="guide-lead mt-3 max-w-2xl leading-relaxed">
                    Откройте лист <b class="text-neutral-text">«Товары»</b> и впишите свои позиции, по строке на товар.
                    Серые колонки это поля каталога, жёлтые «Характеристика&nbsp;N» вы переименовываете под себя.
                    Обязательны всего три поля: <b class="text-neutral-text">Артикул</b>, <b class="text-neutral-text">Название</b> и <b class="text-neutral-text">Цена</b>.
                </p>

                <figure class="mt-6">
                    <div class="overflow-hidden rounded-xl border border-neutral-border bg-white shadow-sm">
                        <div class="flex items-center gap-2 border-b border-neutral-border bg-slate-50 px-4 py-2.5">
                            <span class="material-symbols-outlined text-neutral-text-secondary" style="font-size:18px">table_chart</span>
                            <span class="text-xs font-bold text-neutral-text-secondary">Лист «Товары»: общий вид</span>
                            <span class="ml-auto rounded-md bg-primary/10 px-2 py-0.5 text-[10px] font-bold uppercase tracking-wide text-primary">Скриншот A</span>
                        </div>
                        <img src="/static/img/catalog-guide/02-sheet-overview.png${asset}"
                             alt="Лист «Товары»: серая шапка колонок, жёлтые «Характеристика N» и строки-примеры"
                             loading="lazy" class="w-full">
                    </div>
                    <figcaption class="mt-2.5 px-1 text-sm text-neutral-text-secondary">
                        Три обязательных колонки: <b class="text-neutral-text">Артикул</b>, <b class="text-neutral-text">Название</b>, <b class="text-neutral-text">Цена</b>.
                        Нажмите на картинку, чтобы увеличить.
                    </figcaption>
                </figure>

                <div class="mt-6 rounded-xl border-2 border-primary/25 bg-primary/[0.04] p-5">
                    <div class="flex items-center gap-2">
                        <span class="material-symbols-outlined text-primary" style="font-size:22px">priority_high</span>
                        <p class="text-sm font-bold text-neutral-text">Три обязательных поля. Без них строка не загрузится</p>
                    </div>
                    <div class="mt-4 grid gap-3 sm:grid-cols-3">
                        <div class="rounded-lg border border-neutral-border bg-white px-4 py-3">
                            <p class="text-base font-bold text-neutral-text">Артикул</p>
                            <p class="mt-0.5 text-xs text-neutral-text-secondary">Уникальный код, напр. ART-001</p>
                        </div>
                        <div class="rounded-lg border border-neutral-border bg-white px-4 py-3">
                            <p class="text-base font-bold text-neutral-text">Название</p>
                            <p class="mt-0.5 text-xs text-neutral-text-secondary">Понятное имя товара</p>
                        </div>
                        <div class="rounded-lg border border-neutral-border bg-white px-4 py-3">
                            <p class="text-base font-bold text-neutral-text">Цена</p>
                            <p class="mt-0.5 text-xs text-neutral-text-secondary">Число от 0 и больше</p>
                        </div>
                    </div>
                </div>

                <div class="mt-6 grid gap-5 sm:grid-cols-2">
                    <figure>
                        <div class="overflow-hidden rounded-xl border border-neutral-border bg-white shadow-sm">
                            <div class="flex items-center gap-2 border-b border-neutral-border bg-slate-50 px-4 py-2.5">
                                <span class="material-symbols-outlined text-neutral-text-secondary" style="font-size:18px">arrow_drop_down_circle</span>
                                <span class="text-xs font-bold text-neutral-text-secondary">Выпадающие списки</span>
                                <span class="ml-auto rounded-md bg-primary/10 px-2 py-0.5 text-[10px] font-bold uppercase tracking-wide text-primary">B</span>
                            </div>
                            <img src="/static/img/catalog-guide/03-dropdowns.png${asset}"
                                 alt="Открытый выпадающий список «Ед. измерения»: значения выбираются, а не пишутся вручную"
                                 loading="lazy" class="w-full">
                        </div>
                    </figure>
                    <figure>
                        <div class="overflow-hidden rounded-xl border border-neutral-border bg-white shadow-sm">
                            <div class="flex items-center gap-2 border-b border-neutral-border bg-slate-50 px-4 py-2.5">
                                <span class="material-symbols-outlined text-neutral-text-secondary" style="font-size:18px">image</span>
                                <span class="text-xs font-bold text-neutral-text-secondary">Фото 1…8 со ссылками</span>
                                <span class="ml-auto rounded-md bg-primary/10 px-2 py-0.5 text-[10px] font-bold uppercase tracking-wide text-primary">C</span>
                            </div>
                            <img src="/static/img/catalog-guide/04-photo-columns.png${asset}"
                                 alt="Колонки «Фото 1…8» со вставленными ссылками, где «Фото 1» это главное изображение"
                                 loading="lazy" class="w-full">
                        </div>
                    </figure>
                </div>

                <div class="mt-8 rounded-xl border border-neutral-border bg-white p-5 shadow-sm">
                    <div class="flex items-center gap-2">
                        <span class="material-symbols-outlined text-primary" style="font-size:22px">style</span>
                        <h3 class="text-base font-bold text-neutral-text">Варианты товара и характеристики</h3>
                    </div>
                    <p class="mt-2 max-w-2xl text-sm leading-relaxed text-neutral-text-secondary">
                        Чтобы один товар имел несколько вариантов (цвета, размеры), сделайте несколько строк с
                        <b class="text-neutral-text">одинаковым «Артикулом модели»</b> и разными значениями в колонке-характеристике.
                        Систему интересует именно «Артикул модели»: по нему строки объединяются в один товар с вариантами.
                    </p>
                    <div class="mt-4 grid gap-5 sm:grid-cols-2">
                        <figure>
                            <div class="overflow-hidden rounded-lg border border-neutral-border bg-white">
                                <div class="flex items-center gap-2 border-b border-neutral-border bg-slate-50 px-4 py-2.5">
                                    <span class="text-xs font-bold text-neutral-text-secondary">Строки становятся вариантами</span>
                                    <span class="ml-auto rounded-md bg-primary/10 px-2 py-0.5 text-[10px] font-bold uppercase tracking-wide text-primary">D</span>
                                </div>
                                <img src="/static/img/catalog-guide/05-variants-rows.png${asset}"
                                     alt="Несколько строк с одинаковым «Артикулом модели» и разными значениями «Цвет»: объединяются в варианты одного товара"
                                     loading="lazy" class="w-full">
                            </div>
                        </figure>
                        <figure>
                            <div class="overflow-hidden rounded-lg border border-neutral-border bg-white">
                                <div class="flex items-center gap-2 border-b border-neutral-border bg-slate-50 px-4 py-2.5">
                                    <span class="text-xs font-bold text-neutral-text-secondary">Переименование характеристики</span>
                                    <span class="ml-auto rounded-md bg-primary/10 px-2 py-0.5 text-[10px] font-bold uppercase tracking-wide text-primary">E</span>
                                </div>
                                <img src="/static/img/catalog-guide/06-rename-attribute.png${asset}"
                                     alt="Заголовок колонки «Характеристика 1» переименован в «Цвет»"
                                     loading="lazy" class="w-full">
                            </div>
                        </figure>
                    </div>
                </div>

                <div class="mt-6 flex items-start gap-3 rounded-xl border-2 border-rose-200 bg-rose-50/50 px-4 py-4">
                    <span class="material-symbols-outlined shrink-0 text-rose-600" style="font-size:24px">error</span>
                    <div>
                        <p class="text-sm font-bold text-rose-900">Так нельзя: дубли артикулов</p>
                        <p class="mt-1 text-sm leading-relaxed text-rose-900/90">
                            Два товара с одинаковым <b>Артикулом</b> это ошибка. В шаблоне такие ячейки подсвечиваются розовым.
                            Если нужны варианты одного товара, это не дубль: используйте общий <b>«Артикул модели»</b>,
                            а сам <b>«Артикул»</b> у каждой строки оставьте уникальным.
                        </p>
                    </div>
                </div>

                <div id="fields" class="mt-12 scroll-mt-6">
                    <div class="flex items-center gap-2">
                        <span class="material-symbols-outlined text-neutral-text-secondary" style="font-size:22px">view_list</span>
                        <h3 class="text-lg font-bold text-neutral-text">Все поля шаблона</h3>
                    </div>
                    <p class="mt-2 text-sm text-neutral-text-secondary">Что вписывать в каждую колонку и что значит пустая ячейка.</p>

                    <div class="mt-4 overflow-x-auto rounded-xl border border-neutral-border bg-white shadow-sm">
                        <table class="field-table w-full border-collapse text-left text-sm">
                            <thead>
                                <tr class="border-b border-neutral-border bg-slate-50 text-[11px] font-bold uppercase tracking-wider text-neutral-text-secondary">
                                    <th class="px-4 py-3">Колонка</th>
                                    <th class="px-4 py-3 text-center whitespace-nowrap">Обязательно</th>
                                    <th class="px-4 py-3">Что вводить</th>
                                    <th class="px-4 py-3">Подсказка / проверка</th>
                                </tr>
                            </thead>
                            <tbody class="divide-y divide-neutral-border align-top">
                                <tr>
                                    <td class="px-4 py-3 font-bold text-neutral-text">Артикул</td>
                                    <td class="px-4 py-3 text-center"><span class="material-symbols-outlined text-emerald-500" style="font-size:20px">check_circle</span></td>
                                    <td class="px-4 py-3 text-neutral-text">Уникальный код товара (ART-001)</td>
                                    <td class="px-4 py-3 text-neutral-text-secondary">Дубли подсвечиваются розовым</td>
                                </tr>
                                <tr>
                                    <td class="px-4 py-3 font-bold text-neutral-text">Артикул модели</td>
                                    <td class="px-4 py-3 text-center text-neutral-text-secondary">—</td>
                                    <td class="px-4 py-3 text-neutral-text">Один код для строк одной модели (цвета, размеры)</td>
                                    <td class="px-4 py-3 text-neutral-text-secondary">Группирует варианты</td>
                                </tr>
                                <tr>
                                    <td class="px-4 py-3 font-bold text-neutral-text">Название</td>
                                    <td class="px-4 py-3 text-center"><span class="material-symbols-outlined text-emerald-500" style="font-size:20px">check_circle</span></td>
                                    <td class="px-4 py-3 text-neutral-text">Понятное название</td>
                                    <td class="px-4 py-3 text-neutral-text-secondary">—</td>
                                </tr>
                                <tr>
                                    <td class="px-4 py-3 font-bold text-neutral-text">Категория</td>
                                    <td class="px-4 py-3 text-center text-neutral-text-secondary">—</td>
                                    <td class="px-4 py-3 text-neutral-text">Ваша папка («Диваны» или «Мебель / Диваны») либо номер нашей полки вида [#123]</td>
                                    <td class="px-4 py-3 text-neutral-text-secondary">Номер приходит из выгрузки каталога. Не меняйте его на слова</td>
                                </tr>
                                <tr>
                                    <td class="px-4 py-3 font-bold text-neutral-text">Бренд</td>
                                    <td class="px-4 py-3 text-center text-neutral-text-secondary">—</td>
                                    <td class="px-4 py-3 text-neutral-text">Производитель</td>
                                    <td class="px-4 py-3 text-neutral-text-secondary">—</td>
                                </tr>
                                <tr>
                                    <td class="px-4 py-3 font-bold text-neutral-text">Цена</td>
                                    <td class="px-4 py-3 text-center"><span class="material-symbols-outlined text-emerald-500" style="font-size:20px">check_circle</span></td>
                                    <td class="px-4 py-3 text-neutral-text">Число от 0 и больше</td>
                                    <td class="px-4 py-3 text-neutral-text-secondary">Без букв: «договорная» и «от 1000» не пройдут</td>
                                </tr>
                                <tr>
                                    <td class="px-4 py-3 font-bold text-neutral-text">Старая цена</td>
                                    <td class="px-4 py-3 text-center text-neutral-text-secondary">—</td>
                                    <td class="px-4 py-3 text-neutral-text">Цена до скидки</td>
                                    <td class="px-4 py-3 text-neutral-text-secondary">Число от 0 и больше</td>
                                </tr>
                                <tr>
                                    <td class="px-4 py-3 font-bold text-neutral-text">Остаток</td>
                                    <td class="px-4 py-3 text-center text-neutral-text-secondary">—</td>
                                    <td class="px-4 py-3 text-neutral-text">Количество. Пусто значит «учёт не ведём», 0 значит «нет в наличии»</td>
                                    <td class="px-4 py-3 text-neutral-text-secondary">Число от 0 и больше</td>
                                </tr>
                                <tr>
                                    <td class="px-4 py-3 font-bold text-neutral-text">Ед. измерения</td>
                                    <td class="px-4 py-3 text-center text-neutral-text-secondary">—</td>
                                    <td class="px-4 py-3 text-neutral-text">шт, м², п.м., компл, упак, кг, л</td>
                                    <td class="px-4 py-3 text-neutral-text-secondary">Выпадающий список</td>
                                </tr>
                                <tr>
                                    <td class="px-4 py-3 font-bold text-neutral-text">Фото 1 … Фото 8</td>
                                    <td class="px-4 py-3 text-center text-neutral-text-secondary">—</td>
                                    <td class="px-4 py-3 text-neutral-text">Ссылки на изображения. «Фото 1» это главное</td>
                                    <td class="px-4 py-3 text-neutral-text-secondary">Ссылка должна открываться без пароля</td>
                                </tr>
                                <tr>
                                    <td class="px-4 py-3 font-bold text-neutral-text">Товар на заказ</td>
                                    <td class="px-4 py-3 text-center text-neutral-text-secondary">—</td>
                                    <td class="px-4 py-3 text-neutral-text">да / нет (пусто значит «нет»)</td>
                                    <td class="px-4 py-3 text-neutral-text-secondary">Выпадающий список</td>
                                </tr>
                                <tr>
                                    <td class="px-4 py-3 font-bold text-neutral-text">Опубликовать</td>
                                    <td class="px-4 py-3 text-center text-neutral-text-secondary">—</td>
                                    <td class="px-4 py-3 text-neutral-text">да / нет (пусто значит «да, виден покупателям»)</td>
                                    <td class="px-4 py-3 text-neutral-text-secondary">Выпадающий список</td>
                                </tr>
                                <tr>
                                    <td class="px-4 py-3 font-bold text-neutral-text">О товаре / Комплектация / Гарантия / Доп. информация</td>
                                    <td class="px-4 py-3 text-center text-neutral-text-secondary">—</td>
                                    <td class="px-4 py-3 text-neutral-text">Короткие блоки, до 300 символов</td>
                                    <td class="px-4 py-3 text-neutral-text-secondary">Проверка длины</td>
                                </tr>
                                <tr>
                                    <td class="px-4 py-3 font-bold text-neutral-text">Описание</td>
                                    <td class="px-4 py-3 text-center text-neutral-text-secondary">—</td>
                                    <td class="px-4 py-3 text-neutral-text">Подробное описание</td>
                                    <td class="px-4 py-3 text-neutral-text-secondary">—</td>
                                </tr>
                                <tr>
                                    <td class="px-4 py-3 font-bold text-neutral-text">Характеристика 1…5</td>
                                    <td class="px-4 py-3 text-center text-neutral-text-secondary">—</td>
                                    <td class="px-4 py-3 text-neutral-text">Переименуйте колонку («Цвет», «Размер») и впишите значение</td>
                                    <td class="px-4 py-3 text-neutral-text-secondary">Жёлтые колонки, можно добавлять свои</td>
                                </tr>
                            </tbody>
                        </table>
                    </div>
                </div>
            </section>

            <section id="step-3" class="mt-16 scroll-mt-6 border-t border-neutral-border pt-12">
                <div class="flex items-center gap-3">
                    <span class="flex size-9 items-center justify-center rounded-full bg-primary text-base font-bold text-white">3</span>
                    <h2 class="text-2xl font-bold tracking-tight text-neutral-text">Загрузите файл</h2>
                </div>
                <p class="guide-lead mt-3 max-w-2xl leading-relaxed">
                    Мастер загрузки спрашивает <b class="text-neutral-text">«С чего начнём?»</b> и просит выбрать формат.
                    Для файла из шага 1 берите тот, что помечен <b class="text-neutral-text">«Рекомендуем»</b>:
                    это наш шаблон. Дальше перетащите файл в окно или нажмите
                    <b class="text-neutral-text">«Выбрать файл»</b>.
                </p>

                <div class="mt-6 overflow-x-auto rounded-xl border border-neutral-border bg-white p-4 shadow-sm">
                    <div class="flex min-w-[640px] items-center gap-1">
                        <div class="flex shrink-0 items-center gap-2">
                            <span class="flex size-6 items-center justify-center rounded-full bg-primary text-xs font-bold text-white">1</span>
                            <span class="text-xs font-bold text-primary">Файл</span>
                        </div>
                        <div class="h-px min-w-[16px] flex-1 bg-slate-200"></div>
                        <div class="flex shrink-0 items-center gap-2">
                            <span class="flex size-6 items-center justify-center rounded-full bg-slate-200 text-xs font-bold text-slate-500">2</span>
                            <span class="text-xs font-bold text-neutral-text-secondary">Проверка</span>
                        </div>
                        <div class="h-px min-w-[16px] flex-1 bg-slate-200"></div>
                        <div class="flex shrink-0 items-center gap-2">
                            <span class="flex size-6 items-center justify-center rounded-full bg-slate-200 text-xs font-bold text-slate-500">3</span>
                            <span class="text-xs font-bold text-neutral-text-secondary">Подтверждение</span>
                        </div>
                        <div class="h-px min-w-[16px] flex-1 bg-slate-200"></div>
                        <div class="flex shrink-0 items-center gap-2">
                            <span class="flex size-6 items-center justify-center rounded-full bg-slate-200 text-xs font-bold text-slate-500">4</span>
                            <span class="text-xs font-bold text-neutral-text-secondary">Обновление</span>
                        </div>
                        <div class="h-px min-w-[16px] flex-1 bg-slate-200"></div>
                        <div class="flex shrink-0 items-center gap-2">
                            <span class="flex size-6 items-center justify-center rounded-full bg-slate-200 text-xs font-bold text-slate-500">5</span>
                            <span class="text-xs font-bold text-neutral-text-secondary">Фото</span>
                        </div>
                        <div class="h-px min-w-[16px] flex-1 bg-slate-200"></div>
                        <div class="flex shrink-0 items-center gap-2">
                            <span class="flex size-6 items-center justify-center rounded-full bg-slate-200 text-xs font-bold text-slate-500">6</span>
                            <span class="text-xs font-bold text-neutral-text-secondary">Готово</span>
                        </div>
                    </div>
                </div>
                <p class="mt-2 px-1 text-xs text-neutral-text-secondary">
                    Шесть шагов мастера: <b class="text-neutral-text">Файл → Проверка → Подтверждение → Обновление → Фото → Готово</b>.
                    На телефоне ленты нет, вместо неё строка «Шаг 2 из 6: Проверка».
                </p>

                <div class="mt-6 rounded-xl border border-neutral-border bg-white p-5 shadow-sm">
                    <p class="text-sm font-bold text-neutral-text">Что мастер примет</p>
                    <ul class="mt-3 flex flex-col gap-2 text-sm leading-relaxed text-neutral-text-secondary">
                        <li class="flex items-start gap-2.5">
                            <span class="material-symbols-outlined mt-0.5 shrink-0 text-neutral-text-secondary" style="font-size:20px">description</span>
                            <span>Формат <b class="text-neutral-text">.xlsx</b>, размер до <b class="text-neutral-text">50&nbsp;МБ</b>.
                            Какие расширения принимает выбранный формат, написано прямо под кнопкой выбора файла.</span>
                        </li>
                        <li class="flex items-start gap-2.5">
                            <span class="material-symbols-outlined mt-0.5 shrink-0 text-neutral-text-secondary" style="font-size:20px">link_off</span>
                            <span>Некоторые форматы приезжают только по ссылке и файлом не грузятся.
                            Мастер скажет об этом прямо и отправит заводить источник.</span>
                        </li>
                        <li class="flex items-start gap-2.5">
                            <span class="material-symbols-outlined mt-0.5 shrink-0 text-neutral-text-secondary" style="font-size:20px">schedule</span>
                            <span>Если загрузок много, ваша встанет в очередь.
                            Ждать обычно приходится <b class="text-neutral-text">1&nbsp;–&nbsp;2 минуты</b>.</span>
                        </li>
                    </ul>
                </div>

                <div class="mt-6 flex items-start gap-3 rounded-xl border border-amber-200 bg-amber-50/60 px-4 py-4">
                    <span class="material-symbols-outlined shrink-0 text-amber-600" style="font-size:24px">info</span>
                    <div>
                        <p class="text-sm font-bold text-amber-900">Ничего не обновится, пока вы не подтвердите</p>
                        <p class="mt-1 text-sm leading-relaxed text-amber-900/90">
                            Сразу после загрузки мы только читаем и проверяем файл: каталог не трогается.
                            Окно можно закрыть, проверка продолжится в фоне. Она будет видна на странице
                            импорта карточкой <b>«Идёт сейчас»</b>, а когда закончится, там появится
                            <b>«Файл проверен, ждёт вашего подтверждения»</b>.
                        </p>
                    </div>
                </div>
            </section>

            <section id="step-4" class="mt-16 scroll-mt-6 border-t border-neutral-border pt-12">
                <div class="flex items-center gap-3">
                    <span class="flex size-9 items-center justify-center rounded-full bg-emerald-500 text-base font-bold text-white">4</span>
                    <h2 class="text-2xl font-bold tracking-tight text-neutral-text">Проверьте и подтвердите</h2>
                </div>
                <p class="guide-lead mt-3 max-w-2xl leading-relaxed">
                    Экран <b class="text-neutral-text">«Готово к обновлению»</b> сначала говорит,
                    сколько товаров мы прочитали в файле, а потом показывает три числа:
                    что изменится в каталоге, если применить.
                </p>

                <div class="mt-6 grid gap-3 sm:grid-cols-3">
                    <div class="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-4">
                        <div class="flex items-center gap-2">
                            <span class="flex size-8 items-center justify-center rounded-lg bg-emerald-500 text-white"><span class="material-symbols-outlined" style="font-size:18px">add_circle</span></span>
                            <p class="text-xs font-bold uppercase tracking-wide text-neutral-text-secondary">Появятся</p>
                        </div>
                        <p class="mt-2 text-xs leading-relaxed text-neutral-text-secondary">
                            Товары из файла, которых в каталоге ещё нет.
                        </p>
                    </div>
                    <div class="rounded-xl border border-primary/20 bg-primary/5 px-4 py-4">
                        <div class="flex items-center gap-2">
                            <span class="flex size-8 items-center justify-center rounded-lg bg-primary text-white"><span class="material-symbols-outlined" style="font-size:18px">autorenew</span></span>
                            <p class="text-xs font-bold uppercase tracking-wide text-neutral-text-secondary">Уже в каталоге</p>
                        </div>
                        <p class="mt-2 text-xs leading-relaxed text-neutral-text-secondary">
                            Товары, которые у вас есть. Обновим их, если в файле что-то изменилось.
                        </p>
                    </div>
                    <div class="rounded-xl border border-rose-200 bg-rose-50 px-4 py-4">
                        <div class="flex items-center gap-2">
                            <span class="flex size-8 items-center justify-center rounded-lg bg-rose-500 text-white"><span class="material-symbols-outlined" style="font-size:18px">delete</span></span>
                            <p class="text-xs font-bold uppercase tracking-wide text-neutral-text-secondary">Удалятся</p>
                        </div>
                        <p class="mt-2 text-xs leading-relaxed text-neutral-text-secondary">
                            Пока галочка ниже выключена, здесь стоит «не выбрано»: удалять мы ничего не будем.
                        </p>
                    </div>
                </div>

                <p class="mt-4 max-w-2xl text-sm leading-relaxed text-neutral-text-secondary">
                    Средняя карточка называется «Уже в каталоге», а не «Обновятся», намеренно.
                    До записи мы не знаем, поменялось ли у товара хоть одно поле.
                    Обещать правку тому, у кого в файле всё то же самое, было бы неправдой.
                </p>

                <div class="mt-6 rounded-xl border-2 border-rose-200 bg-rose-50/50 p-5">
                    <div class="flex items-start gap-3">
                        <span class="material-symbols-outlined shrink-0 text-rose-600" style="font-size:24px">warning</span>
                        <div>
                            <p class="text-sm font-bold text-rose-900">Галочка «Удалить товары, которых нет в файле» это самое важное место</p>
                            <p class="mt-1 text-sm leading-relaxed text-rose-900/90">
                                Единственное место, где можно случайно навредить. Логика простая:
                            </p>
                            <ul class="mt-3 flex flex-col gap-2 text-sm text-rose-900/90">
                                <li class="flex items-start gap-2">
                                    <span class="material-symbols-outlined mt-0.5 shrink-0 text-rose-600" style="font-size:18px">check_box</span>
                                    <span><b>Включена</b>: товары из каталога, которых нет в файле, будут <b>удалены</b>.
                                    Включайте, только если ваш файл это полный каталог.</span>
                                </li>
                                <li class="flex items-start gap-2">
                                    <span class="material-symbols-outlined mt-0.5 shrink-0 text-rose-600" style="font-size:18px">check_box_outline_blank</span>
                                    <span><b>Выключена</b>: старые товары останутся как есть.
                                    Так безопаснее, если вы заливаете только часть позиций.</span>
                                </li>
                            </ul>
                        </div>
                    </div>
                </div>

                <div class="mt-6 rounded-xl border border-neutral-border bg-white p-5 shadow-sm">
                    <div class="flex items-center gap-2">
                        <span class="material-symbols-outlined text-amber-600" style="font-size:22px">report</span>
                        <h3 class="text-base font-bold text-neutral-text">Блок «Замечания»</h3>
                    </div>
                    <p class="mt-2 max-w-2xl text-sm leading-relaxed text-neutral-text-secondary">
                        Здесь перечислены строки, с которыми что-то не так. Замечания
                        <b class="text-neutral-text">не останавливают импорт</b>: такие строки просто пропускаются,
                        а остальной каталог обновляется. Список стоит просмотреть, чтобы потом доправить
                        пропущенные товары.
                    </p>
                </div>

                <p class="mt-6 max-w-2xl leading-relaxed guide-lead">
                    Когда всё сошлось, нажмите <b class="text-neutral-text">«Подтвердить и обновить каталог»</b>.
                    Дальше мы записываем товары, а после них в фоне подтягиваем фотографии.
                </p>
            </section>

            <section id="shelves" class="mt-16 scroll-mt-6 border-t border-neutral-border pt-12">
                <div class="flex items-center gap-3">
                    <span class="flex size-9 items-center justify-center rounded-full bg-primary text-white"><span class="material-symbols-outlined" style="font-size:20px">category</span></span>
                    <h2 class="text-2xl font-bold tracking-tight text-neutral-text">Куда положить товары</h2>
                </div>
                <p class="guide-lead mt-3 max-w-2xl leading-relaxed">
                    Это второй шаг пути, и чаще всего именно он остаётся несделанным.
                    В вашей выгрузке товары лежат по своим папкам: «Диваны», «Кухни / Фасады».
                    У нас каталог свой, общий на всех поставщиков. Пока мы не знаем,
                    какой нашей полке отвечает ваша папка, товары лежат в каталоге,
                    но покупателям их не видно.
                </p>
                <p class="guide-lead mt-3 max-w-2xl leading-relaxed">
                    Это не ошибка импорта. Экран импорта говорит об этом синей карточкой
                    <b class="text-neutral-text">«папки из вашей выгрузки ждут ответа»</b>,
                    и она ведёт на страницу <b class="text-neutral-text">«Куда положить товары»</b>.
                </p>

                <div class="mt-6 grid gap-3 sm:grid-cols-2">
                    <div class="rounded-xl border border-neutral-border bg-white p-5 shadow-sm">
                        <div class="flex items-center gap-2">
                            <span class="material-symbols-outlined text-primary" style="font-size:22px">pending_actions</span>
                            <p class="text-sm font-bold text-neutral-text">Вкладка «Ждут ответа»</p>
                        </div>
                        <p class="mt-2 text-sm leading-relaxed text-neutral-text-secondary">
                            Папки, про которые вопрос ещё открыт. У каждой видно её путь в вашей выгрузке
                            и сколько товаров за ней стоит. Выберите полку нашего каталога, и товары лягут туда.
                        </p>
                        <p class="mt-2 text-sm leading-relaxed text-neutral-text-secondary">
                            Папок бывает больше сотни. Есть поиск по названию и выбор сразу нескольких.
                        </p>
                    </div>
                    <div class="rounded-xl border border-neutral-border bg-white p-5 shadow-sm">
                        <div class="flex items-center gap-2">
                            <span class="material-symbols-outlined text-emerald-600" style="font-size:22px">task_alt</span>
                            <p class="text-sm font-bold text-neutral-text">Вкладка «Разобрано»</p>
                        </div>
                        <p class="mt-2 text-sm leading-relaxed text-neutral-text-secondary">
                            Папки, у которых полка уже выбрана. Здесь её можно поменять
                            или вернуть папку в очередь.
                        </p>
                        <p class="mt-2 text-sm leading-relaxed text-neutral-text-secondary">
                            Возврат в очередь уводит товары с витрины: они снова ждут ответа.
                            Те, что вы разложили руками, остаются на полках.
                        </p>
                    </div>
                </div>

                <div class="mt-6 rounded-xl border border-neutral-border bg-white p-5 shadow-sm">
                    <div class="flex items-center gap-2">
                        <span class="material-symbols-outlined text-amber-600" style="font-size:22px">inventory_2</span>
                        <h3 class="text-base font-bold text-neutral-text">Смешанная папка и «Разложить по полкам»</h3>
                    </div>
                    <p class="mt-2 max-w-2xl text-sm leading-relaxed text-neutral-text-secondary">
                        Бывает, что папка называется общо: «Декор», «Мебель». Одной полки для неё нет,
                        и мы кладём такие товары в раздел каталога, а не на полку.
                        Покупатель найдёт их только в разделе, и об этом говорит жёлтая карточка
                        на экране импорта.
                    </p>
                    <p class="mt-2 max-w-2xl text-sm leading-relaxed text-neutral-text-secondary">
                        Нажатие открывает экран <b class="text-neutral-text">«Разложить по полкам»</b>.
                        Мы разбираем названия товаров и подбираем полку сами: остаётся проверить список
                        и подтвердить. Товар, который сюда не подходит, снимите с флажка, он подождёт.
                        Если по названию мы ничего не поняли, экран так и скажет: полку придётся выбрать самому.
                    </p>
                </div>

                <div class="mt-6 flex items-start gap-3 rounded-xl border border-sky-200 bg-sky-50/60 px-4 py-4">
                    <span class="material-symbols-outlined shrink-0 text-primary" style="font-size:24px">sync</span>
                    <div>
                        <p class="text-sm font-bold text-neutral-text">Ответ даётся один раз</p>
                        <p class="mt-1 text-sm leading-relaxed text-neutral-text">
                            Выбранная полка запоминается за папкой. Следующая синхронизация принесёт
                            новые товары из той же папки, и они лягут туда же сами.
                            Спрашивать мы будем только про папки, которых раньше не было.
                        </p>
                    </div>
                </div>

                <div class="mt-5 flex items-start gap-3 rounded-xl border border-amber-200 bg-amber-50/60 px-4 py-3.5">
                    <span class="material-symbols-outlined shrink-0 text-amber-600" style="font-size:22px">photo_camera</span>
                    <p class="text-sm leading-relaxed text-amber-900">
                        <b>Одно исключение: черновики.</b> Товар, у которого не загрузилось ни одной фотографии,
                        остаётся черновиком и на витрину не выходит даже с выбранной полкой.
                        Поправьте ссылки на фото и загрузите файл ещё раз или добавьте фото прямо в карточке товара.
                    </p>
                </div>
            </section>

            <section id="after" class="mt-16 scroll-mt-6 border-t border-neutral-border pt-12">
                <div class="flex items-center gap-3">
                    <span class="flex size-9 items-center justify-center rounded-full bg-slate-200 text-neutral-text"><span class="material-symbols-outlined" style="font-size:20px">monitoring</span></span>
                    <h2 class="text-2xl font-bold tracking-tight text-neutral-text">После загрузки</h2>
                </div>
                <p class="guide-lead mt-3 max-w-2xl leading-relaxed">
                    Товары записываются сразу, а фотографии подтягиваются в фоне уже после этого.
                    Следить можно на странице импорта, и её спокойно можно закрыть.
                </p>

                <div class="mt-6 grid gap-3 sm:grid-cols-2">
                    <div class="rounded-xl border border-neutral-border bg-white p-5 shadow-sm">
                        <div class="flex items-center gap-2">
                            <span class="material-symbols-outlined text-violet-600" style="font-size:22px">image</span>
                            <p class="text-sm font-bold text-neutral-text">Фотографии</p>
                        </div>
                        <p class="mt-2 text-sm leading-relaxed text-neutral-text-secondary">
                            Экран показывает «Загружено X из Y» и три числа: готово, осталось, не загрузилось.
                            Если несколько ссылок не открылись, каталог от этого не пострадает:
                            товары уже записаны.
                        </p>
                    </div>
                    <div class="rounded-xl border border-neutral-border bg-white p-5 shadow-sm">
                        <div class="flex items-center gap-2">
                            <span class="material-symbols-outlined text-neutral-text-secondary" style="font-size:22px">history</span>
                            <p class="text-sm font-bold text-neutral-text">История</p>
                        </div>
                        <p class="mt-2 text-sm leading-relaxed text-neutral-text-secondary">
                            Блок «Последние импорты» хранит каждый запуск: откуда пришло,
                            сколько добавлено, обновлено и удалено. Строку можно открыть
                            и посмотреть разбор того прогона.
                        </p>
                    </div>
                </div>

                <h3 class="mt-10 text-lg font-bold text-neutral-text">Разбор: «что не загрузилось»</h3>
                <p class="mt-2 max-w-2xl text-sm leading-relaxed text-neutral-text-secondary">
                    Плитка «Не загрузилось» открывает список причин, а каждая причина
                    раскрывается в список товаров с названием, артикулом и тем, чего им не хватило.
                    Список можно скопировать или скачать файлом и передать тому, кто ведёт ваш магазин.
                </p>

                <div class="mt-4 overflow-hidden rounded-xl border border-neutral-border bg-white shadow-sm">
                    <table class="field-table w-full border-collapse text-left text-sm">
                        <thead>
                            <tr class="border-b border-neutral-border bg-slate-50 text-[11px] font-bold uppercase tracking-wider text-neutral-text-secondary">
                                <th class="px-4 py-3">Причина на экране</th>
                                <th class="px-4 py-3">Что делать</th>
                            </tr>
                        </thead>
                        <tbody class="divide-y divide-neutral-border align-top">
                            <tr>
                                <td class="px-4 py-3 font-bold text-neutral-text">Не заполнена цена</td>
                                <td class="px-4 py-3 text-neutral-text-secondary">
                                    Проставьте цену в своей выгрузке. Если цена есть, но лежит в другом поле
                                    или в описании, напишите нам: настроим правило, перезагружать не придётся.
                                </td>
                            </tr>
                            <tr>
                                <td class="px-4 py-3 font-bold text-neutral-text">Цена написана не числом</td>
                                <td class="px-4 py-3 text-neutral-text-secondary">
                                    В поле стоит «договорная», «от 1000» или пробелы внутри числа.
                                    Оставьте число без букв.
                                </td>
                            </tr>
                            <tr>
                                <td class="px-4 py-3 font-bold text-neutral-text">Нет названия</td>
                                <td class="px-4 py-3 text-neutral-text-secondary">Без названия товар не показать на витрине.</td>
                            </tr>
                            <tr>
                                <td class="px-4 py-3 font-bold text-neutral-text">Нет артикула</td>
                                <td class="px-4 py-3 text-neutral-text-secondary">
                                    Артикул нужен, чтобы при следующей загрузке узнать тот же товар,
                                    а не завести второй.
                                </td>
                            </tr>
                            <tr>
                                <td class="px-4 py-3 font-bold text-neutral-text">Артикул повторяется</td>
                                <td class="px-4 py-3 text-neutral-text-secondary">
                                    Два разных товара с одним артикулом. Каталог оставит один:
                                    разведите их разными артикулами.
                                </td>
                            </tr>
                            <tr>
                                <td class="px-4 py-3 font-bold text-neutral-text">Строка не разобралась</td>
                                <td class="px-4 py-3 text-neutral-text-secondary">
                                    Так выглядит обрезанный файл или выгрузка не того формата.
                                    Проверьте, что файл сохранился полностью.
                                </td>
                            </tr>
                            <tr>
                                <td class="px-4 py-3 font-bold text-neutral-text">Не удаётся скачать выгрузку</td>
                                <td class="px-4 py-3 text-neutral-text-secondary">
                                    Ссылку закрыли паролем, перенесли или удалили.
                                    Проверьте, открывается ли она у вас в браузере.
                                </td>
                            </tr>
                            <tr>
                                <td class="px-4 py-3 font-bold text-neutral-text">Формат не распознан</td>
                                <td class="px-4 py-3 text-neutral-text-secondary">
                                    Напишите нам: разберём и добавим. Пока товары можно загрузить таблицей.
                                </td>
                            </tr>
                        </tbody>
                    </table>
                </div>

                <div class="mt-5 flex items-start gap-3 rounded-xl border border-sky-200 bg-sky-50/60 px-4 py-3.5">
                    <span class="material-symbols-outlined shrink-0 text-primary" style="font-size:22px">info</span>
                    <p class="text-sm leading-relaxed text-neutral-text">
                        В том же разборе отдельной строкой стоят папки, которые ждут категории.
                        Это не ошибка, и строка ведёт на страницу «Куда положить товары».
                    </p>
                </div>
            </section>

            <section id="export" class="mt-16 scroll-mt-6 border-t border-neutral-border pt-12">
                <div class="flex items-center gap-3">
                    <span class="flex size-9 items-center justify-center rounded-full bg-primary/10 text-primary"><span class="material-symbols-outlined" style="font-size:20px">upload</span></span>
                    <h2 class="text-2xl font-bold tracking-tight text-neutral-text">Выгрузка каталога</h2>
                </div>
                <p class="guide-lead mt-3 max-w-2xl leading-relaxed">
                    Кнопка <b class="text-neutral-text">«Выгрузить»</b> в шапке страницы импорта собирает
                    ваши товары в файл <b class="text-neutral-text">того же формата, что и шаблон</b>.
                    Скачали, поправили, загрузили обратно: переделывать ничего не нужно.
                </p>
                <p class="guide-lead mt-3 max-w-2xl leading-relaxed">
                    Это самый быстрый способ массовой правки. Поменять цены у трёхсот товаров
                    в Excel проще, чем открывать триста карточек.
                </p>
                <p class="guide-lead mt-3 max-w-2xl leading-relaxed">
                    Кнопка стоит в шапке с вашей первой загрузки. Неважно, как товары приехали:
                    загруженные таблицей выгружаются наравне с приехавшими по ссылке.
                </p>

                <div class="mt-6 rounded-xl border border-neutral-border bg-white p-5 shadow-sm">
                    <p class="text-sm font-bold text-neutral-text">Что можно выгрузить</p>
                    <ul class="mt-3 flex flex-col gap-2.5 text-sm leading-relaxed text-neutral-text-secondary">
                        <li class="flex items-start gap-2.5">
                            <span class="material-symbols-outlined mt-0.5 shrink-0 text-primary" style="font-size:20px">inventory</span>
                            <span><b class="text-neutral-text">«Весь каталог»</b>: все ваши товары одним файлом.</span>
                        </li>
                        <li class="flex items-start gap-2.5">
                            <span class="material-symbols-outlined mt-0.5 shrink-0 text-primary" style="font-size:20px">checklist</span>
                            <span><b class="text-neutral-text">«Выбранные категории»</b>: отметьте нужные в списке.
                            Категория берётся вместе с подкатегориями. Есть поиск по названию.</span>
                        </li>
                        <li class="flex items-start gap-2.5">
                            <span class="material-symbols-outlined mt-0.5 shrink-0 text-primary" style="font-size:20px">pending_actions</span>
                            <span><b class="text-neutral-text">«Товары без категории»</b>: те, чьи папки ещё ждут ответа.
                            Товары без артикула в файл не войдут, и экран скажет, сколько их.</span>
                        </li>
                    </ul>
                </div>

                <div class="mt-6 flex items-start gap-3 rounded-xl border-2 border-amber-200 bg-amber-50/60 px-4 py-4">
                    <span class="material-symbols-outlined shrink-0 text-amber-600" style="font-size:24px">warning</span>
                    <div>
                        <p class="text-sm font-bold text-amber-900">Колонка «Категория» в выгруженном файле бывает двух видов</p>
                        <ul class="mt-2 flex flex-col gap-2 text-sm leading-relaxed text-amber-900/90">
                            <li>
                                У товаров из вашей выгрузки стоит <b>название вашей папки</b>: «Диваны»,
                                «Мебель / Кухни». Это то же, что приехало по ссылке.
                            </li>
                            <li>
                                У товаров, которые вы разложили руками, стоит <b>номер полки</b>
                                вида <b>[#123]</b>. Так мы запоминаем ваш выбор.
                            </li>
                        </ul>
                        <p class="mt-2 text-sm leading-relaxed text-amber-900/90">
                            <b>Номер не «исправляйте» на название.</b> Иначе товар при загрузке уйдёт обратно
                            в папку и потеряет полку, которую вы ему выбрали.
                            Если перенести товар нужно, номер поменяйте на другой номер.
                        </p>
                    </div>
                </div>

                <p class="mt-6 max-w-2xl leading-relaxed guide-lead">
                    Поправленный файл загружается обычным путём:
                    <b class="text-neutral-text">«Добавить товары»</b>, затем
                    <b class="text-neutral-text">«Таблицей Excel по нашему шаблону»</b>.
                    Галочку удаления при этом лучше оставить выключенной, если выгружали
                    не весь каталог, а часть.
                </p>
            </section>

            <section id="faq" class="mt-16 scroll-mt-6 border-t border-neutral-border pt-12">
                <div class="flex items-center gap-3">
                    <span class="flex size-9 items-center justify-center rounded-full bg-slate-200 text-neutral-text"><span class="material-symbols-outlined" style="font-size:20px">help</span></span>
                    <h2 class="text-2xl font-bold tracking-tight text-neutral-text">Частые вопросы и ошибки</h2>
                </div>

                <div class="mt-6 flex flex-col gap-3">
                    <details class="guide-faq group rounded-xl border border-neutral-border bg-white shadow-sm" open>
                        <summary class="flex items-center gap-3 px-5 py-4">
                            <span class="material-symbols-outlined text-primary" style="font-size:22px">visibility_off</span>
                            <span class="text-sm font-bold text-neutral-text">Импорт прошёл, а товаров на витрине нет</span>
                            <span class="faq-chevron material-symbols-outlined ml-auto text-neutral-text-secondary" style="font-size:22px">expand_more</span>
                        </summary>
                        <div class="px-5 pb-5 pl-[60px] text-sm leading-relaxed text-neutral-text-secondary">
                            Самая частая причина: папки вашей выгрузки ещё ждут полки. Откройте
                            <b class="text-neutral-text">«Куда положить товары»</b> и выберите полку для каждой.
                            Вторая причина: у товара не загрузилось ни одной фотографии, и он остался черновиком.
                            Третья: товар отмечен «Опубликовать: нет» в самом файле.
                        </div>
                    </details>

                    <details class="guide-faq group rounded-xl border border-neutral-border bg-white shadow-sm">
                        <summary class="flex items-center gap-3 px-5 py-4">
                            <span class="material-symbols-outlined text-rose-500" style="font-size:22px">block</span>
                            <span class="text-sm font-bold text-neutral-text">«Файл не похож на официальный шаблон»</span>
                            <span class="faq-chevron material-symbols-outlined ml-auto text-neutral-text-secondary" style="font-size:22px">expand_more</span>
                        </summary>
                        <div class="px-5 pb-5 pl-[60px] text-sm leading-relaxed text-neutral-text-secondary">
                            Не удаляйте лист <b class="text-neutral-text">«Инструкция»</b> и не меняйте версию шаблона:
                            именно по этой скрытой метке система узнаёт свой файл. Чужой файл без этого листа отклоняется.
                            Если потеряли, скачайте шаблон заново и перенесите данные.
                        </div>
                    </details>

                    <details class="guide-faq group rounded-xl border border-neutral-border bg-white shadow-sm">
                        <summary class="flex items-center gap-3 px-5 py-4">
                            <span class="material-symbols-outlined text-amber-500" style="font-size:22px">rule</span>
                            <span class="text-sm font-bold text-neutral-text">Товар не загрузился или пропущен</span>
                            <span class="faq-chevron material-symbols-outlined ml-auto text-neutral-text-secondary" style="font-size:22px">expand_more</span>
                        </summary>
                        <div class="px-5 pb-5 pl-[60px] text-sm leading-relaxed text-neutral-text-secondary">
                            Проверьте три обязательных поля: <b class="text-neutral-text">Артикул</b>,
                            <b class="text-neutral-text">Название</b>, <b class="text-neutral-text">Цена</b>.
                            Убедитесь, что нет <b class="text-neutral-text">дублей артикулов</b>, в шаблоне они подсвечены розовым.
                            Цена должна быть числом от 0. Причина по каждой строке видна в разборе «Что не загрузилось».
                        </div>
                    </details>

                    <details class="guide-faq group rounded-xl border border-neutral-border bg-white shadow-sm">
                        <summary class="flex items-center gap-3 px-5 py-4">
                            <span class="material-symbols-outlined text-rose-500" style="font-size:22px">delete_forever</span>
                            <span class="text-sm font-bold text-neutral-text">Можно завести две ссылки на разные категории?</span>
                            <span class="faq-chevron material-symbols-outlined ml-auto text-neutral-text-secondary" style="font-size:22px">expand_more</span>
                        </summary>
                        <div class="px-5 pb-5 pl-[60px] text-sm leading-relaxed text-neutral-text-secondary">
                            Лучше не надо. У каждого источника есть галочка «удалять товары, пропавшие из выгрузки».
                            С двумя частичными выгрузками каждая видит чужие товары как пропавшие и убирает их с витрины.
                            Правило простое: <b class="text-neutral-text">один магазин, один источник</b>.
                            Если выгрузку нужно разделить, напишите в поддержку: мы настроим правило разбора на одной ссылке.
                        </div>
                    </details>

                    <details class="guide-faq group rounded-xl border border-neutral-border bg-white shadow-sm">
                        <summary class="flex items-center gap-3 px-5 py-4">
                            <span class="material-symbols-outlined text-primary" style="font-size:22px">description</span>
                            <span class="text-sm font-bold text-neutral-text">Лимит и формат файла</span>
                            <span class="faq-chevron material-symbols-outlined ml-auto text-neutral-text-secondary" style="font-size:22px">expand_more</span>
                        </summary>
                        <div class="px-5 pb-5 pl-[60px] text-sm leading-relaxed text-neutral-text-secondary">
                            Файл <b class="text-neutral-text">.xlsx, до 50&nbsp;МБ</b>. Если каталог очень большой,
                            разбейте его на несколько файлов и загрузите по очереди. Галочку удаления при этом выключите,
                            иначе части будут стирать друг друга.
                        </div>
                    </details>

                    <details class="guide-faq group rounded-xl border border-neutral-border bg-white shadow-sm">
                        <summary class="flex items-center gap-3 px-5 py-4">
                            <span class="material-symbols-outlined text-neutral-text-secondary" style="font-size:22px">help_center</span>
                            <span class="text-sm font-bold text-neutral-text">Что значат пустые ячейки</span>
                            <span class="faq-chevron material-symbols-outlined ml-auto text-neutral-text-secondary" style="font-size:22px">expand_more</span>
                        </summary>
                        <div class="px-5 pb-5 pl-[60px] text-sm leading-relaxed text-neutral-text-secondary">
                            Пустой <b class="text-neutral-text">«Остаток»</b> значит «учёт не ведём»: товар не помечается
                            как «нет в наличии». А <b class="text-neutral-text">0</b> значит именно «нет в наличии».
                            Пустой <b class="text-neutral-text">«Опубликовать»</b> значит «да, виден покупателям».
                            Пустой <b class="text-neutral-text">«Товар на заказ»</b> значит «нет».
                        </div>
                    </details>

                    <details class="guide-faq group rounded-xl border border-neutral-border bg-white shadow-sm">
                        <summary class="flex items-center gap-3 px-5 py-4">
                            <span class="material-symbols-outlined text-violet-500" style="font-size:22px">image</span>
                            <span class="text-sm font-bold text-neutral-text">Фото долго грузятся или часть не загрузилась</span>
                            <span class="faq-chevron material-symbols-outlined ml-auto text-neutral-text-secondary" style="font-size:22px">expand_more</span>
                        </summary>
                        <div class="px-5 pb-5 pl-[60px] text-sm leading-relaxed text-neutral-text-secondary">
                            Это нормально: фото тянутся по ссылкам в фоне уже после обновления каталога.
                            Экран называет причины и показывает примеры ссылок, которые не открылись.
                            Поправьте их в файле и загрузите его повторно, остальной каталог трогать не нужно.
                            Товар, у которого не загрузилось ни одного фото, остаётся черновиком.
                        </div>
                    </details>

                    <details class="guide-faq group rounded-xl border border-neutral-border bg-white shadow-sm">
                        <summary class="flex items-center gap-3 px-5 py-4">
                            <span class="material-symbols-outlined text-neutral-text-secondary" style="font-size:22px">delete</span>
                            <span class="text-sm font-bold text-neutral-text">Что будет, если удалить источник</span>
                            <span class="faq-chevron material-symbols-outlined ml-auto text-neutral-text-secondary" style="font-size:22px">expand_more</span>
                        </summary>
                        <div class="px-5 pb-5 pl-[60px] text-sm leading-relaxed text-neutral-text-secondary">
                            Товары, которые с него приехали, останутся в каталоге, но обновляться перестанут.
                            Есть одна опасность: если у вас остался другой источник с галочкой удаления,
                            на ближайшей синхронизации он увидит эти товары как пропавшие у себя
                            и уберёт их с витрины. Экран предупредит об этом перед удалением.
                        </div>
                    </details>

                    <details class="guide-faq group rounded-xl border border-neutral-border bg-white shadow-sm">
                        <summary class="flex items-center gap-3 px-5 py-4">
                            <span class="material-symbols-outlined text-neutral-text-secondary" style="font-size:22px">schedule</span>
                            <span class="text-sm font-bold text-neutral-text">«Файл не найден» на проверенном импорте</span>
                            <span class="faq-chevron material-symbols-outlined ml-auto text-neutral-text-secondary" style="font-size:22px">expand_more</span>
                        </summary>
                        <div class="px-5 pb-5 pl-[60px] text-sm leading-relaxed text-neutral-text-secondary">
                            Проверка прошла, а сам файл мы больше не храним: подтверждать нечего.
                            Числа на экране остались от той проверки. Загрузите файл заново.
                            Если импорт приехал по ссылке, нажмите «Обновить источник»:
                            мы скачаем выгрузку сами и проверим её ещё раз.
                        </div>
                    </details>
                </div>

                <div class="mt-10 flex flex-col items-start gap-4 rounded-2xl border border-primary/15 bg-gradient-to-br from-primary/[0.06] via-primary/[0.02] to-transparent px-6 py-6 sm:flex-row sm:items-center">
                    <div class="flex size-14 shrink-0 items-center justify-center rounded-2xl bg-primary text-white shadow-sm">
                        <span class="material-symbols-outlined" style="font-size:28px">rocket_launch</span>
                    </div>
                    <div class="flex-1">
                        <p class="text-base font-bold text-neutral-text">Готовы обновить каталог?</p>
                        <p class="mt-1 text-sm leading-relaxed text-neutral-text-secondary">
                            Скачайте шаблон, заполните своими товарами и загрузите.
                            Проверка пройдёт до изменений, и каталог не тронется без вашего подтверждения.
                        </p>
                    </div>
                    <div class="flex shrink-0 flex-wrap gap-2">
                        <a href="/static/templates/catalog-import-template.xlsx" download
                           class="inline-flex items-center justify-center gap-2 rounded-lg border border-neutral-border bg-white px-4 h-11 text-sm font-bold text-neutral-text shadow-sm transition-all hover:bg-gray-50 active:scale-[0.98]">
                            <span class="material-symbols-outlined" style="font-size:20px">download</span> Шаблон XLSX
                        </a>
                        <a href="/catalog-import"
                           class="inline-flex items-center justify-center gap-2 rounded-lg bg-primary px-5 h-11 text-sm font-bold text-white shadow-sm transition-all hover:bg-primary-dark active:scale-[0.98]">
                            <span class="material-symbols-outlined" style="font-size:20px">add</span> Добавить товары
                        </a>
                    </div>
                </div>

                <p class="mt-10 text-center text-xs text-neutral-text-secondary">ЭРА · Панель управления · Импорт и выгрузка каталога</p>
            </section>
        </main>
    </div>
</div>

<div id="guide-lightbox" class="lightbox" role="dialog" aria-modal="true" aria-hidden="true">
    <button type="button" class="lightbox__close" aria-label="Закрыть">
        <span class="material-symbols-outlined" style="font-size:26px">close</span>
    </button>
    <img alt="">
</div>
`;
}
