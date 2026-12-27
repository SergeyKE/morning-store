import argparse
import csv
import json
import os
import re
import secrets
from collections import defaultdict
from datetime import date
from getpass import getpass
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent
AD_LIMIT = 15
STOCK_LIMIT = 7
DROP_LIMIT = 30
MIN_BASE = 5


def read_sales(path):
    products = defaultdict(dict)
    dates = set()
    with path.open(encoding="utf-8-sig", newline="") as f:
        rows = csv.DictReader(f, strict=True)
        if rows.fieldnames != "date sku name orders revenue ads stock".split():
            raise ValueError("Проверьте заголовок и разделитель в sales.csv")
        for i, row in enumerate(rows, 2):
            try:
                day = date.fromisoformat(row["date"])
                sku = row["sku"]
                name = row["name"].strip()
                values = [int(row[k]) for k in ("orders", "revenue", "ads", "stock")]
                if None in row or min(values) < 0 or not re.fullmatch("[A-Z0-9-]{1,24}", sku):
                    raise ValueError
                if not name or len(name) > 40 or not name.isprintable():
                    raise ValueError
            except (TypeError, ValueError, AttributeError):
                raise ValueError(f"Ошибка данных в строке {i}") from None
            if day in products[sku]:
                raise ValueError(f"Повтор {sku} за {day}")
            products[sku][day] = (name, *values)
            dates.add(day)
    if len(dates) != 3 or (max(dates) - min(dates)).days != 2:
        raise ValueError("Нужны три полных дня подряд")
    for sku, history in products.items():
        if history.keys() != dates:
            raise ValueError(f"{sku}: пропущен день")
    return max(dates), {k: [v[d] for d in sorted(dates)] for k, v in products.items()}


def priority(cases, days, share, drop):
    # 1-NN. Запаса на неделю достаточно, дальше расстояние не растёт.
    def cover(value):
        return min(value, STOCK_LIMIT)

    def distance(case):
        d, a, p, _ = case
        stock_gap = (cover(days) - cover(d)) / STOCK_LIMIT
        ad_gap = (min(share, 40) - a) / AD_LIMIT
        drop_gap = (max(0, drop) - p) / DROP_LIMIT
        return stock_gap**2 + ad_gap**2 + drop_gap**2

    return min(cases, key=distance)[3]


def analyze(sku, rows, cases):
    name, orders, revenue, ads, stock = rows[-1]
    base = (rows[0][1] + rows[1][1]) / 2
    pace = (2 * base + orders) / 3
    days = stock / pace if pace else float("inf")
    share = 100 * ads / revenue if revenue else 0
    drop = 100 * (base - orders) / base if base >= MIN_BASE else 0
    low = stock == 0 or days < STOCK_LIMIT
    wasted = ads > 0 and revenue == 0
    facts, actions = [], []
    if low:
        facts.append(f"осталось {stock} шт. (≈{days:.1f} дн.)" if stock else "остаток 0")
        actions.append("уточнить дату поставки")
    if wasted:
        facts.append(f"реклама {ads} ₽ при нулевой выручке")
        actions.append("сверить заказы и списания по кампании")
    elif share > AD_LIMIT:
        facts.append(f"реклама {share:.1f}% выручки")
        actions.append("проверить дневной лимит рекламы" if low else "сверить ставки с маржой")
    if drop >= DROP_LIMIT:
        facts.append(f"заказы с {base:g} до {orders} (-{drop:.0f}%)")
        if not low:
            actions.append("сравнить показы, цену и конверсию")
    if not facts:
        return None
    rank = 4 if wasted or stock == 0 else priority(cases, days, share, drop)
    if days <= 2:
        rank = max(3, rank)
    text = f"{name} · {sku}\n" + ", ".join(facts).capitalize() + ".\n" + ", ".join(actions).capitalize() + "."
    return rank, days, text


def report(path):
    day, products = read_sales(path)
    with (ROOT / "cases.csv").open(encoding="utf-8") as f:
        cases = [list(map(int, row.values())) for row in csv.DictReader(f)]
    alerts = [a for sku, rows in products.items() if (a := analyze(sku, rows, cases))]
    alerts.sort(key=lambda a: (-a[0], a[1], a[2]))
    header = f"Магазин за {day:%d.%m.%Y} | Проверить {len(alerts)} из {len(products)}"
    lines = [a[2] for a in alerts] or ["По заданным порогам отклонений нет."]
    full = "\n\n".join([header] + lines)
    short = "\n\n".join([header] + lines[:5])
    if len(alerts) > 5:
        short += f"\n\nЕщё {len(alerts)-5} в отчёте за {day}."
    return day, full, short


def telegram(token, method, params):
    if not re.fullmatch(r"\d+:[A-Za-z0-9_-]+", token):
        raise ValueError("Проверьте токен")
    body = json.dumps(params, ensure_ascii=False).encode()
    request = Request(f"https://api.telegram.org/bot{token}/{method}", data=body,
                      headers={"Content-Type": "application/json"})
    try:
        with urlopen(request, timeout=10) as response:
            result = json.load(response)
    except HTTPError as exc:
        raise ValueError(f"Telegram: HTTP {exc.code}. Проверьте доступ бота к чату.") from None
    except (URLError, OSError, ValueError):
        raise ValueError("Нет подтверждения от Telegram. Перед повтором проверьте чат.") from None
    if not result.get("ok"):
        raise ValueError("Telegram отклонил запрос")
    return result.get("result")


def private_chat(token):
    code = secrets.token_hex(12)
    input(f"Отправьте боту в личку код {code} и нажмите Enter здесь. ")
    updates = telegram(token, "getUpdates", {"timeout": 2})
    for update in reversed(updates):
        msg = update.get("message", {})
        if (msg.get("text") == code and msg["chat"]["type"] == "private"
                and msg.get("from", {}).get("id") == msg["chat"]["id"]):
            return str(msg["chat"]["id"])
    raise ValueError("Код не найден. Используйте отдельного бота без webhook или укажите chat_id.")


def send(text, token, chat):
    if not re.fullmatch(r"[1-9][0-9]*", chat):
        raise ValueError("Разрешён только личный чат")
    receipt = telegram(token, "sendMessage", {"chat_id": chat, "text": text, "protect_content": True})
    if (not receipt or not receipt.get("message_id") or receipt.get("chat", {}).get("type") != "private"
            or str(receipt["chat"]["id"]) != chat):
        raise ValueError("Telegram не подтвердил отправку")


def save_report(path):
    day, full, short = report(path)
    folder = ROOT / "reports"
    folder.mkdir(exist_ok=True)
    (folder / f"{day}.txt").write_text(full + "\n", encoding="utf-8")
    return short


def main():
    parser = argparse.ArgumentParser(description="Сводка за последний день выгрузки")
    parser.add_argument("csv", type=Path, nargs="?", default=ROOT / "sales.csv")
    parser.add_argument("--send", action="store_true", help="отправить в Telegram")
    args = parser.parse_args()
    short = save_report(args.csv)
    print(short, flush=True)
    if args.send:
        token = os.getenv("TELEGRAM_BOT_TOKEN") or getpass("Токен бота: ")
        chat = os.getenv("TELEGRAM_CHAT_ID") or private_chat(token.strip())
        send(short, token.strip(), chat.strip())
        print("\nTelegram подтвердил отправку.")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, csv.Error) as error:
        raise SystemExit(str(error))
