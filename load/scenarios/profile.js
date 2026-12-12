import http from "k6/http";
import exec from "k6/execution";
import { Counter } from "k6/metrics";

import { BASE, STORAGE } from "../config.js";
import { checkCard, checkFile, checkPage, checkWrite } from "../validators/api.js";

// Профиль нагрузки: смена библиотекаря на абонементе. Вес — доля операции в общем
// потоке запросов, сумма весов — 100. Одна итерация — один запрос. Обоснование
// весов — в отчёте; после второго этапа профиль не меняется.
export const PROFILE = [
  { op: "loans", weight: 22, run: loans },                 // журнал: основной экран, открывается после каждого действия
  { op: "loans_filter", weight: 12, run: loansFiltered },  // журнал с фильтром: выдачи читателя или книги
  { op: "books_search", weight: 18, run: booksSearch },    // книгу ищут чаще, чем берут
  { op: "book_card", weight: 12, run: bookCard },          // проверка свободного экземпляра перед выдачей
  { op: "readers_search", weight: 8, run: readersSearch }, // читателя находят по ФИО
  { op: "reader_card", weight: 10, run: readerCard },      // проверка просрочки и штрафа перед выдачей
  { op: "loan_card", weight: 5, run: loanCard },           // подробности выдачи из журнала
  { op: "issue", weight: 6, run: issue },                  // выдача
  { op: "return", weight: 5, run: giveBack },              // возврат: чуть реже выдачи, часть книг на руках
  { op: "summary", weight: 1, run: summary },              // сводку смотрят несколько раз за день
  { op: "me", weight: 1, run: me },                        // учётная запись: раз за сеанс при открытии интерфейса
];

// Объём рабочего наполнения: идентификаторы берутся из этих диапазонов.
const READERS = 3000;
const BOOKS = 10000;
const LOANS = 100000;
const COVERS = 300;
const SCANS = 30;

const BOOK_WORDS = ["дом", "берег", "город", "сад", "путь", "ветер", "маяк", "остров",
  "Тихий", "Северный", "Забытый", "архив", "поезд", "Иванов", "Смирнов", "Орлов"];
const READER_WORDS = ["Иван", "Анна", "Петров", "Соколов", "Мария", "Алексеев",
  "Ольга", "Козлов", "Дмитрий", "Егоров"];
const STATUSES = ["active", "overdue", "returned"];

// Отказы по правилам варианта: экземпляр уже выдан, выдача уже закрыта.
const refusals = new Counter("rule_refusals");

// Код 409 — правильный ответ, а не ошибка: в http_req_failed он не попадает.
const expectRefusal = http.expectedStatuses({ min: 200, max: 299 }, 409);

// Расписание: сто ячеек с операциями в перемешанном порядке. Номер итерации выбирает
// ячейку, поэтому доли операций точные, а каждая выдача и каждый возврат получают
// свой порядковый номер даже в разных виртуальных пользователях.
function buildSchedule(active) {
  const slots = [];
  for (const p of active) {
    for (let i = 0; i < p.weight; i++) slots.push({ p, ordinal: i });
  }
  let seed = 20261104; // постоянное зерно: порядок одинаков во всех прогонах
  const random = () => {
    seed = (seed + 0x6d2b79f5) | 0;
    let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
  for (let i = slots.length - 1; i > 0; i--) {
    const j = Math.floor(random() * (i + 1));
    [slots[i], slots[j]] = [slots[j], slots[i]];
  }
  return slots;
}

// Опыт с урезанным профилем: -e EXCLUDE=loans,loans_filter убирает операции из смеси.
const EXCLUDE = (__ENV.EXCLUDE || "").split(",").filter((s) => s);
const ACTIVE = PROFILE.filter((p) => !EXCLUDE.includes(p.op));
const SCHEDULE = buildSchedule(ACTIVE);

// Сколько выдач и возвратов будет за ступень: столько записей готовит setup().
export function writesNeeded(rate, seconds) {
  const need = (op) => {
    const p = ACTIVE.find((x) => x.op === op);
    if (!p) return 0;
    return Math.ceil((rate * seconds * p.weight) / SCHEDULE.length) + p.weight;
  };
  return { issues: need("issue"), returns: need("return") };
}

function pick(list) {
  return list[Math.floor(Math.random() * list.length)];
}

function id(max) {
  return 1 + Math.floor(Math.random() * max);
}

function get(path, op) {
  return http.get(`${BASE}${path}`, { tags: { operation: op, profile: "librarian" } });
}

function post(path, body, op) {
  return http.post(`${BASE}${path}`, body, {
    headers: { "Content-Type": "application/json" },
    responseCallback: expectRefusal,
    tags: { operation: op, profile: "librarian" },
  });
}

export function loans() {
  const page = 1 + Math.floor(Math.random() * 3);
  checkPage(get(`/api/loans?page=${page}`, "loans"), "журнал");
}

export function bookFile() {
  const kind = Math.random() < 0.8 ? "cover" : "scan";
  const book = id(kind === "cover" ? COVERS : SCANS);
  let response = http.get(`${BASE}/api/books/${book}/files/${kind}`, {
    redirects: 0,
    responseType: "binary",
    tags: { operation: `file_${kind}`, profile: "librarian" },
  });
  if (response.status === 307) {
    const [, host, path] = /^https?:\/\/([^/]+)(\/.*)$/.exec(response.headers.Location);
    response = http.get(`${STORAGE}${path}`, {
      headers: { Host: host },
      responseType: "binary",
      tags: { operation: `storage_${kind}`, profile: "librarian" },
    });
  }
  checkFile(response, "файл книги");
}

function loansFiltered() {
  const r = Math.random();
  let query;
  if (r < 0.34) query = `status=${pick(STATUSES)}`;
  else if (r < 0.67) query = `reader_id=${id(READERS)}`;
  else query = `book_id=${id(BOOKS)}`;
  checkPage(get(`/api/loans?${query}`, "loans_filter"), "журнал с фильтром");
}

function booksSearch() {
  checkPage(get(`/api/books?q=${encodeURIComponent(pick(BOOK_WORDS))}`, "books_search"), "поиск книг");
}

function bookCard() {
  checkCard(get(`/api/books/${id(BOOKS)}`, "book_card"), "карточка книги", "copies");
}

function readersSearch() {
  checkPage(get(`/api/readers?q=${encodeURIComponent(pick(READER_WORDS))}`, "readers_search"), "поиск читателей");
}

function readerCard() {
  checkCard(get(`/api/readers/${id(READERS)}`, "reader_card"), "карточка читателя", "stats");
}

function loanCard() {
  checkCard(get(`/api/loans/${id(LOANS)}`, "loan_card"), "карточка выдачи", "book");
}

function summary() {
  checkCard(get("/api/summary", "summary"), "сводка", "top_books");
}

function me() {
  checkCard(get("/api/me", "me"), "учётная запись", "login");
}

// Выдача: свой свободный экземпляр на каждую итерацию. Если экземпляры подготовленного
// списка кончились и он пошёл по кругу, сервис законно ответит отказом 409.
function issue(data, n) {
  const body = JSON.stringify({
    copy_id: data.copies[n % data.copies.length],
    reader_id: data.readers[n % data.readers.length],
  });
  const r = post("/api/loans", body, "issue");
  checkWrite(r, "выдача", 201);
  if (r.status === 409) refusals.add(1);
}

// Возврат: своя незакрытая выдача из наполнения на каждую итерацию.
function giveBack(data, n) {
  const r = post(`/api/loans/${data.loans[n % data.loans.length]}/return`, null, "return");
  checkWrite(r, "возврат", 200);
  if (r.status === 409) refusals.add(1);
}

// Смешанный сценарий: одна итерация — один запрос очередной операции расписания.
export function librarianStep(data) {
  const i = exec.scenario.iterationInTest;
  const { p, ordinal } = SCHEDULE[i % SCHEDULE.length];
  const cycle = Math.floor(i / SCHEDULE.length);
  return p.run(data, cycle * p.weight + ordinal);
}

// Одна операция заданного вида — для проверочного прогона.
export function runOperation(op, data) {
  return PROFILE.find((p) => p.op === op).run(data, 0);
}
