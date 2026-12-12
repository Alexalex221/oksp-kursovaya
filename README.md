# Сервис выдачи книг в библиотеке

Учёт выдачи книг на абонементе: библиотекарь выдаёт экземпляр читателю, принимает
возврат, видит просрочку и штраф, а сводка показывает, сколько книг на руках,
сколько из них просрочено и какие книги берут чаще прочих. Учебный сервис
курсовой работы по дисциплине «Оптимизация клиент-серверных приложений», вариант 1.

Правила:

- экземпляр выдаётся, только если он свободен и у читателя нет просроченных выдач;
- срок пользования — 14 дней, при возврате фиксируется дата;
- просрочка — дни между сроком возврата и фактической датой (для невозвращённой
  книги — по сегодняшний день), штраф — 10 ₽ за день просрочки.

## Требования

- Docker 29 с Compose v2 — всё остальное работает в контейнерах;
- образы: `python:3.12-slim` (Python 3.12, FastAPI 0.115, SQLAlchemy 2.0 + asyncpg),
  `postgres:16-alpine`, `bitnamilegacy/minio:2025.4.22`.

## Установка и запуск

    git clone https://github.com/Alexalex221/oksp-kursovaya.git
    cd oksp-kursovaya
    cp .env.example .env
    docker compose up -d --build
    docker compose exec api python db/manage.py schema
    docker compose exec api python db/manage.py seed small

Рабочее наполнение (100 000 выдач, до минуты) вместо малого:

    docker compose exec api python db/manage.py seed work

Наполнение воспроизводимо: перед загрузкой таблицы очищаются, генератор работает
от постоянного зерна и фиксированной даты, повторный запуск даёт ту же базу.
Число записей по таблицам:

    docker compose exec api python db/manage.py counts

| Таблица  | Малое | Рабочее |
|----------|------:|--------:|
| readers  |    50 |   3 000 |
| books    |   100 |  10 000 |
| copies   |   200 |  30 000 |
| loans    |   300 | 100 000 |
| book_files |   7 |     330 |

Файлы книг — тестовый набор: обложка (PNG 400×600, около 220 КБ) у первых
300 книг и скан титульного листа (PNG 1240×1754, около 1,3 МБ) у первых 30
книг, в малом наполнении — 5 обложек и 2 скана. Каждый файл строится из номера
книги и постоянного зерна (`db/files.py`), поэтому контрольная сумма файла не
меняется от запуска к запуску.

Файлы лежат в MinIO, бакет `aleksandr-alekseenko-files`, консоль — http://localhost:9001.

    docker compose exec api python db/manage.py files
    docker compose exec api python db/manage.py move-files

## Переменные окружения

| Переменная        | Назначение                                        | Пример                 |
|-------------------|---------------------------------------------------|------------------------|
| PREFIX            | префикс работы: имя проекта, базы данных и схемы  | aleksandr_alekseenko   |
| APP_PORT          | порт сервиса на машине                            | 8081                   |
| DB_PORT           | порт PostgreSQL на машине                         | 55432                  |
| POSTGRES_USER     | пользователь базы данных                          | library                |
| POSTGRES_PASSWORD | пароль базы данных                                | changeme               |
| SECRET_KEY        | ключ подписи сеансовой куки                       | changeme               |
| API_WORKERS       | число процессов сервиса (по умолчанию 1)          | 1                      |
| DB_POOL_SIZE      | постоянных соединений в пуле одного процесса      | 10                     |
| DB_MAX_OVERFLOW   | дополнительных соединений сверх пула              | 10                     |
| S3_PORT           | порт хранилища MinIO на машине                    | 9000                   |
| S3_CONSOLE_PORT   | порт консоли MinIO на машине                      | 9001                   |
| S3_ACCESS_KEY     | пользователь хранилища                            | library                |
| S3_SECRET_KEY     | пароль хранилища (не короче 8 символов)           | changeme123            |
| S3_BUCKET         | бакет с файлами книг                              | aleksandr-alekseenko-files |

## Проверка работоспособности

Интерфейс открывается по адресу http://localhost:8081, учётная запись —
`librarian` / `librarian`. После входа открывается список выдач; карточки
выдачи, читателя и книги открываются по ссылкам, сводка — пунктом «Сводка».

## Тесты

    docker compose exec api pytest

Тесты операций создают и наполняют собственную схему `<PREFIX>_test`, рабочие
данные не затрагиваются.

## Нагрузочные тесты

Тесты k6 лежат в каталоге [load/](load/) и запускаются одноразовым контейнером в
сети стенда. Профиль нагрузки — смена библиотекаря, вес каждой операции задан в
[load/scenarios/profile.js](load/scenarios/profile.js), сумма весов — 100. Модель
нагрузки открытая: частота в запросах в секунду не зависит от ответов сервиса.
Вход выполняется один раз до нагрузки и в результаты не попадает.

Перед каждым испытанием база наполняется заново: операции записи добавляют данные.

    docker compose exec api python db/manage.py seed work

Проверочный прогон — каждая операция профиля один раз:

    docker compose run --rm k6 run /load/tests/smoke.test.js

Ступень смешанного профиля и ступень самой тяжёлой операции (журнал выдач):

    docker compose run --rm k6 run -e SCENARIO=mixed -e RATE=64 -e DURATION=30s /load/tests/load.test.js
    docker compose run --rm k6 run -e SCENARIO=heavy -e RATE=64 -e DURATION=30s /load/tests/load.test.js

Порог записан в тесте: p95 меньше 500 мс и меньше 1 % ошибок. Отказы по правилам
(экземпляр уже выдан, выдача уже закрыта, код 409) — ожидаемые ответы, ошибками
не считаются. `-e EXCLUDE=loans,loans_filter` убирает операции из смеси.

Профиль сервиса под нагрузкой снимается py-spy, он установлен в образе:

    docker compose exec api py-spy record --pid 1 --duration 12 --nonblocking --output /tmp/profile.svg

Опыт с настройкой меняет один параметр запуска, код не трогается. Значения по
умолчанию: `API_WORKERS=1`, `DB_POOL_SIZE=10`, `DB_MAX_OVERFLOW=10`. После опыта
сервис пересоздаётся без этих переменных.

    API_WORKERS=2 docker compose up -d api
    DB_POOL_SIZE=30 docker compose up -d api
    docker compose up -d api

## Программный интерфейс

Все операции, кроме входа, требуют сеансовой куки `library_session`, без неё
отвечают 401. Ошибки возвращаются как `{"detail": ...}`. Даты — `ГГГГ-ММ-ДД`.

| Метод и путь                  | Параметры                                                  | Ответ                                                                                   | Ошибки        |
|-------------------------------|------------------------------------------------------------|-----------------------------------------------------------------------------------------|---------------|
| POST /api/login               | тело: login, password                                      | 200, учётная запись `{id, login, full_name}` и сеансовая кука                            | 401, 422      |
| POST /api/logout              | —                                                          | 204                                                                                     | —             |
| GET /api/me                   | —                                                          | 200, текущая учётная запись                                                             | 401           |
| GET /api/loans                | page ≥ 1, size 1–100, status (active, overdue, returned), reader_id, book_id | 200, `{items: [выдача], total, page, size}`, новые выдачи первыми                | 401, 422      |
| GET /api/loans/{id}           | —                                                          | 200, выдача                                                                             | 401, 404      |
| POST /api/loans               | тело: copy_id, reader_id                                   | 201, созданная выдача                                                                   | 401, 404, 409, 422 |
| POST /api/loans/{id}/return   | тело (необязательно): returned_on, по умолчанию сегодня    | 200, закрытая выдача с просрочкой и штрафом                                             | 401, 404, 409, 422 |
| GET /api/readers              | page, size, q — часть ФИО                                  | 200, `{items: [читатель], total, page, size}`                                           | 401, 422      |
| GET /api/readers/{id}         | —                                                          | 200, читатель, `stats {loans_total, on_hands, overdue, fines_total}`, все его выдачи     | 401, 404      |
| GET /api/books                | page, size, q — часть названия или автора                  | 200, `{items: [книга и число экземпляров], total, page, size}`                          | 401, 422      |
| GET /api/books/{id}           | —                                                          | 200, книга, `loans_total`, экземпляры с состоянием `free` / `on_loan` и текущей выдачей, `files` — файлы книги по виду | 401, 404      |
| GET /api/books/{id}/files/{kind} | kind: cover — обложка, scan — скан титульного листа  | 307, Location — временная ссылка MinIO на 5 минут; по ней хранилище отдаёт байты с Content-Type файла | 401, 404, 422 |
| PUT /api/books/{id}/files/{kind} | тело — байты файла; Content-Type: обложка — image/png, image/jpeg; скан — ещё application/pdf; до 10 МБ | 201 — файл добавлен, 200 — заменён; `{kind, content_type, size, sha256, url}` | 401, 404, 413, 415, 422 |
| GET /api/summary              | —                                                          | 200, `{on_date, copies_total, on_hands, overdue, overdue_share, top_books[10]}`          | 401           |

Выдача — `{id, issued_on, due_on, returned_on, status, overdue_days, fine, reader {id, full_name}, copy {id, inventory_no}, book {id, title, author}}`.

Код 409 — отказ по правилам: экземпляр уже выдан, у читателя есть просроченные
выдачи, выдача уже закрыта, дата возврата раньше выдачи или в будущем.
