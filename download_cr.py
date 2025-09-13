#!/usr/bin/env python3
"""
Скачивание клинических рекомендаций Минздрава РФ через открытый PDF-эндпоинт:
  https://apicr.minzdrav.gov.ru/API.ashx?op=GetClinrecPdf&id=<ID>_<VERSION>

Особенности:
- Только стандартная библиотека (urllib, time, argparse и т.д.).
- Аккуратный rate limit (задержка между запросами).
- Повторы при временных сбоях.
- Проверка Content-Type и сигнатуры %PDF.
- Логи: downloads.csv + index.json (результаты и метаданные).
- Режим «доскачки» — уже загруженные файлы пропускаются.

Примеры запуска:
  python download_cr.py
  python download_cr.py --min-id 1 --max-id 1200 --min-ver 1 --max-ver 5 --delay 0.6 --out ./clinrecs
"""

import argparse
import csv
import json
import os
import sys
import time
import urllib.request
import urllib.error

API_TEMPLATE = "https://apicr.minzdrav.gov.ru/API.ashx?op=GetClinrecPdf&id={id_num}_{ver}"

DEFAULT_MIN_ID = 1
DEFAULT_MAX_ID = 1200      # При необходимости увеличьте
DEFAULT_MIN_VER = 1
DEFAULT_MAX_VER = 5        # Версии обычно небольшие (1..несколько)
DEFAULT_DELAY = 0.5        # Секунды между запросами
DEFAULT_TIMEOUT = 30       # Таймаут HTTP
DEFAULT_RETRIES = 2
DEFAULT_OUTDIR = "clinrecs"

CSV_NAME = "downloads.csv"
INDEX_NAME = "index.json"

UA = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)

def ensure_dir(path: str) -> None:
    if not os.path.isdir(path):
        os.makedirs(path, exist_ok=True)

def mk_filename(id_num: int, ver: int) -> str:
    # Имя файла: cr_<id>_<ver>.pdf
    return f"cr_{id_num}_{ver}.pdf"

def is_pdf_signature(chunk: bytes) -> bool:
    # PDF должен начинаться с %PDF
    return chunk.startswith(b"%PDF")

def download_one(id_num: int, ver: int, outdir: str, timeout: int, retries: int) -> dict:
    """
    Пытается скачать один документ.
    Возвращает dict с полями:
      {
        "id": int,
        "version": int,
        "status": "ok"|"skip_exists"|"not_found"|"bad_type"|"error",
        "url": str,
        "path": str|None,
        "size": int|None,
        "http_code": int|None,
        "content_type": str|None,
        "error": str|None
      }
    """
    url = API_TEMPLATE.format(id_num=id_num, ver=ver)
    filename = mk_filename(id_num, ver)
    filepath = os.path.join(outdir, filename)

    if os.path.exists(filepath) and os.path.getsize(filepath) > 0:
        return {
            "id": id_num, "version": ver, "status": "skip_exists",
            "url": url, "path": filepath, "size": os.path.getsize(filepath),
            "http_code": None, "content_type": None, "error": None
        }

    attempt = 0
    last_err = None
    while attempt <= retries:
        attempt += 1
        req = urllib.request.Request(url, headers={"User-Agent": UA}, method="GET")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                code = getattr(resp, "status", None) or resp.getcode()
                ctype = resp.headers.get("Content-Type", "")
                # Бывают ответы 200 с не-PDF (например, HTML-страница с сообщением)
                # Читаем первый блок для проверки подписи и пишем файл потоком.
                first_chunk = resp.read(4096)
                if code == 200 and (("pdf" in ctype.lower()) or is_pdf_signature(first_chunk)):
                    ensure_dir(outdir)
                    with open(filepath, "wb") as f:
                        f.write(first_chunk)
                        while True:
                            chunk = resp.read(65536)
                            if not chunk:
                                break
                            f.write(chunk)
                    size = os.path.getsize(filepath)
                    return {
                        "id": id_num, "version": ver, "status": "ok",
                        "url": url, "path": filepath, "size": size,
                        "http_code": code, "content_type": ctype, "error": None
                    }
                else:
                    # Не PDF: считаем отсутствием/несоответствием
                    return {
                        "id": id_num, "version": ver, "status": "bad_type",
                        "url": url, "path": None, "size": None,
                        "http_code": code, "content_type": ctype, "error": None
                    }
        except urllib.error.HTTPError as e:
            # 404 и др. коды
            code = e.code
            if code == 404:
                return {
                    "id": id_num, "version": ver, "status": "not_found",
                    "url": url, "path": None, "size": None,
                    "http_code": code, "content_type": None, "error": f"HTTPError: {e}"
                }
            last_err = f"HTTPError: {e}"
            # На некоторые коды (5xx/429) пробуем повторы
            time.sleep(min(2.0 * attempt, 5.0))
        except urllib.error.URLError as e:
            last_err = f"URLError: {e}"
            time.sleep(min(2.0 * attempt, 5.0))
        except Exception as e:
            last_err = f"Exception: {e}"
            time.sleep(min(2.0 * attempt, 5.0))

    return {
        "id": id_num, "version": ver, "status": "error",
        "url": url, "path": None, "size": None,
        "http_code": None, "content_type": None, "error": last_err
    }

def append_csv(outdir: str, rows: list) -> None:
    csv_path = os.path.join(outdir, CSV_NAME)
    header = ["id", "version", "status", "url", "path", "size", "http_code", "content_type", "error"]
    write_header = not os.path.exists(csv_path)
    with open(csv_path, "a", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=header)
        if write_header:
            w.writeheader()
        for r in rows:
            w.writerow(r)

def update_index(outdir: str, rows: list) -> None:
    index_path = os.path.join(outdir, INDEX_NAME)
    data = []
    if os.path.exists(index_path):
        try:
            with open(index_path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            data = []
    data.extend(rows)
    with open(index_path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

def main():
    parser = argparse.ArgumentParser(description="Выкачка клинических рекомендаций Минздрава РФ (PDF).")
    parser.add_argument("--min-id", type=int, default=DEFAULT_MIN_ID, help="Минимальный ID (включительно).")
    parser.add_argument("--max-id", type=int, default=DEFAULT_MAX_ID, help="Максимальный ID (включительно).")
    parser.add_argument("--min-ver", type=int, default=DEFAULT_MIN_VER, help="Минимальная версия (включительно).")
    parser.add_argument("--max-ver", type=int, default=DEFAULT_MAX_VER, help="Максимальная версия (включительно).")
    parser.add_argument("--delay", type=float, default=DEFAULT_DELAY, help="Пауза между запросами, секунды (rate limit).")
    parser.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT, help="HTTP таймаут, сек.")
    parser.add_argument("--retries", type=int, default=DEFAULT_RETRIES, help="Число повторов при сбое.")
    parser.add_argument("--out", type=str, default=DEFAULT_OUTDIR, help="Каталог для сохранения PDF и логов.")
    args = parser.parse_args()

    ensure_dir(args.out)
    results_batch = []

    total = (args.max_id - args.min_id + 1) * (args.max_ver - args.min_ver + 1)
    done = 0

    try:
        for id_num in range(args.min_id, args.max_id + 1):
            for ver in range(args.min_ver, args.max_ver + 1):
                res = download_one(
                    id_num=id_num,
                    ver=ver,
                    outdir=args.out,
                    timeout=args.timeout,
                    retries=args.retries
                )
                results_batch.append(res)
                done += 1

                # Печать прогресса в одну строку
                sys.stdout.write(
                    f"\r[{done}/{total}] id={id_num}_{ver} -> {res['status']}"
                    + (f" ({os.path.basename(res['path'])})" if res.get("path") else "")
                )
                sys.stdout.flush()

                # Сбрасываем логи периодически
                if len(results_batch) >= 20 or done == total:
                    append_csv(args.out, results_batch)
                    update_index(args.out, results_batch)
                    results_batch = []

                time.sleep(max(0.0, args.delay))
    except KeyboardInterrupt:
        # Корректно допишем текущую пачку
        if results_batch:
            append_csv(args.out, results_batch)
            update_index(args.out, results_batch)
        print("\nОстановлено пользователем.", file=sys.stderr)
        return

    print("\nГотово. Файлы и логи сохранены в:", os.path.abspath(args.out))

if __name__ == "__main__":
    main()
