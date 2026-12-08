import Link from "next/link";

import { Icon } from "@/components/icons";

/**
 * Подвал публичных страниц: главной и статей.
 *
 * Вынесен из главной, когда появилась вторая страница с той же рамкой. Реквизиты
 * ИП здесь не украшение: по ним поисковики и проверяющие находят владельца
 * сайта, и две копии этого блока разошлись бы ровно в ИНН.
 *
 * Версия статики приходит пропом, а не вызовом `assetQuery()`: так подвал
 * остаётся годным и для клиентского дерева, если он туда когда-нибудь попадёт.
 */
export function HomeFooter({ version = "" }: { version?: string }) {
  return (
    <footer className="home-footer">
      <div className="home-footer-inner">
        <div className="home-footer-top">
          <div className="home-footer-brand">
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img
              src={`/static/logo.png${version}`}
              alt="Благоустрой"
              style={{ width: 30, height: 30, objectFit: "contain" }}
            />
            <span style={{ fontSize: 14, fontWeight: 700 }}>Благоустрой</span>
            <span style={{ fontSize: 13, color: "#617589" }}>© 2026</span>
          </div>
          <div className="home-footer-links">
            {/* next/link, а не <a>: все эти страницы обслуживает этот же
                сервис, так что переход обходится без перезагрузки, а разметка
                подгружается заранее по наведению. */}
            <Link href="/catalog">Каталог</Link>
            <Link href="/features">Возможности</Link>
            <Link href="/calculators">Калькуляторы</Link>
            <Link href="/about">О проекте</Link>
            <Link href="/for-business">Для бизнеса</Link>
            <Link href="/contact">Контакты</Link>
            <Link href="/download">Скачать</Link>
            <Link href="/privacy">Конфиденциальность</Link>
            <Link href="/terms">Условия использования</Link>
          </div>
        </div>
        <div className="home-footer-legal">
          <p>
            Индивидуальный предприниматель Скорикова Светлана Сергеевна
            <br />
            ИНН 616843421207 · ОГРНИП 321619600130782
          </p>
          <p className="home-footer-contacts">
            <Icon name="mail" />
            <a href="mailto:erablaga@mail.ru">erablaga@mail.ru</a>
          </p>
        </div>
      </div>
    </footer>
  );
}
