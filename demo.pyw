"""Окно для показа тестовой выгрузки без терминала и локальных путей."""
import os
import tkinter as tk
from tkinter import ttk
from concurrent.futures import ThreadPoolExecutor

import morning as m


def show_table():
    global summary
    summary = ""
    deliver.config(state="disabled")
    build.config(state="disabled")
    try:
        day, items = m.read_sales(source)
    except (ValueError, OSError, m.csv.Error):
        status.set("Проверьте sales.csv. Для подробностей запустите python morning.py")
        return
    table.delete(*table.get_children())
    for i, (sku, history) in enumerate(items.items()):
        name, _, revenue, ads, stock = history[-1]
        orders = "   /   ".join(str(row[1]) for row in history)
        table.insert("", "end", values=(sku, name, orders, revenue, ads, stock),
                     tags=("even" if i % 2 == 0 else "odd",))
    table.tkraise()
    status.set(f"По {day:%d.%m.%Y} включительно    •    {len(items)} товаров за 3 дня")
    build.config(state="normal")


def analyze():
    global summary
    try:
        summary = m.save_report(source)
    except (ValueError, OSError, m.csv.Error):
        deliver.config(state="disabled")
        status.set("Проверьте выгрузку и доступ к папке reports")
        return
    preview.config(state="normal")
    preview.delete("1.0", "end")
    preview.insert("end", summary)
    for i, line in enumerate(summary.splitlines(), 1):
        if i == 1 or " · " in line:
            preview.tag_add("title", f"{i}.0", f"{i}.end")
    preview.config(state="disabled")
    preview.tkraise()
    status.set("Полный отчёт сохранён в reports")
    if token and chat:
        deliver.config(state="normal")
    else:
        status.set("Отчёт сохранён. Для отправки нужны настройки Telegram.")


def send_once():
    for btn in buttons:
        btn.config(state="disabled")
    status.set("Жду ответа Telegram...")
    task = worker.submit(m.send, summary, token, chat)

    def check():
        if not task.done():
            window.after(100, check)
            return
        if task.exception():
            status.set("Нет подтверждения. Проверьте чат перед повтором.")
        else:
            status.set("Telegram подтвердил доставку в личный чат")
        load.config(state="normal")
        build.config(state="normal")

    check()


def button(label, command):
    widget = tk.Button(bar, text=label, command=command, bg="#086857", fg="white",
                       activebackground="#095647", activeforeground="white", bd=0,
                       font=("Segoe UI", 11, "bold"), padx=15, pady=9, cursor="hand2")
    widget.pack(side="left", padx=(0, 10))
    return widget


if __name__ == "__main__":
    source = m.ROOT / "sales.csv"
    token = os.environ.pop("TELEGRAM_BOT_TOKEN", "")
    chat = os.environ.pop("TELEGRAM_CHAT_ID", "")
    window = tk.Tk()
    window.title("Утро магазина")
    window.geometry("990x690")
    window.configure(bg="#edf3f4")
    worker = ThreadPoolExecutor(1)
    tk.Label(window, text="Магазин товаров для дома", font=("Segoe UI", 20, "bold"),
             bg="#edf3f4", fg="#122e41").pack(anchor="w", padx=24, pady=(16, 8))
    bar = tk.Frame(window, bg="#edf3f4")
    bar.pack(fill="x", padx=24)
    load = button("1   Загрузить sales.csv", show_table)
    build = button("2   Собрать сводку", analyze)
    deliver = button("3   Отправить в Telegram", send_once)
    buttons = (load, build, deliver)
    for btn in (build, deliver):
        btn.config(state="disabled")
    status = tk.StringVar(value="Выберите загрузку sales.csv")
    tk.Label(window, textvariable=status, font=("Segoe UI", 11), bg="#edf3f4",
             fg="#086857").pack(anchor="w", padx=24, pady=10)
    body = tk.Frame(window, bg="white")
    body.pack(fill="both", expand=True, padx=24, pady=(0, 18))
    style = ttk.Style()
    style.theme_use("clam")
    style.configure("Treeview", font=("Segoe UI", 11), rowheight=32, borderwidth=0)
    style.configure("Treeview.Heading", font=("Segoe UI", 10, "bold"), background="#dae8eb")
    headers = ("SKU", "Товар", "Заказы за 3 дня", "Выручка, ₽", "Реклама, ₽", "Остаток")
    table = ttk.Treeview(body, columns=headers, show="headings")
    for title, width in zip(headers, (105, 212, 161, 130, 130, 100)):
        table.heading(title, text=title)
        table.column(title, width=width, anchor="center")
    table.tag_configure("even", background="#f1f7f7")
    preview = tk.Text(body, wrap="word", font=("Segoe UI", 11), padx=18, pady=10,
                      fg="#122e41", bd=0, state="disabled")
    preview.tag_configure("title", foreground="#086857", font=("Segoe UI", 12, "bold"))
    for panel in (table, preview):
        panel.place(relwidth=1, relheight=1)
    table.tkraise()
    window.mainloop()
