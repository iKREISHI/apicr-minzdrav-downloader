# MindZdrav APICR

## Скачивание клинических рекомендаций Минздрава РФ через открытый PDF-эндпоинт:
  https://apicr.minzdrav.gov.ru/API.ashx?op=GetClinrecPdf&id=<ID>_<VERSION>

## Особенности:
- Аккуратный rate limit (задержка между запросами).
- Повторы при временных сбоях.
- Проверка Content-Type и сигнатуры %PDF.
- Логи: downloads.csv + index.json (результаты и метаданные).
- Режим «доскачки» — уже загруженные файлы пропускаются.

## Примеры запуска:
  ```bash
  uv run download_cr.py
  uv run download_cr.py --min-id 1 --max-id 1200 --min-ver 1 --max-ver 5 --delay 0.6 --out ./clinrecs
  ```

## Установка:
```
uv sync
```