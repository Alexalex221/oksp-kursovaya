import http from "k6/http";
import { fail } from "k6";

import { BASE } from "../config.js";

// Подготовка данных для операций записи. Выполняется в setup(), запросы помечены
// operation: setup, тега profile у них нет, поэтому в пороги и результаты они не входят.
const tags = { tags: { operation: "setup" } };

// Читатели без просрочек: только им правила разрешают выдачу.
function goodReaders(count) {
  const readers = [];
  for (let id = 1; readers.length < count && id <= 3000; id += 7) {
    const r = http.get(`${BASE}/api/readers/${id}`, tags);
    if (r.status === 200 && r.json("stats.overdue") === 0) readers.push(id);
  }
  return readers;
}

// Свободные экземпляры: каждая выдача на ступени берёт свой.
function freeCopies(count) {
  const copies = [];
  for (let id = 11; copies.length < count && id <= 10000; id += 13) {
    const r = http.get(`${BASE}/api/books/${id}`, tags);
    if (r.status !== 200) continue;
    for (const c of r.json("copies")) {
      if (c.status === "free" && copies.length < count) copies.push(c.id);
    }
  }
  return copies;
}

// Незакрытые выдачи из наполнения: каждый возврат на ступени закрывает свою.
function openLoans(count) {
  const loans = [];
  for (let page = 1; loans.length < count; page++) {
    const r = http.get(`${BASE}/api/loans?status=active&size=100&page=${page}`, tags);
    if (r.status !== 200) break;
    const items = r.json("items");
    if (items.length === 0) break;
    for (const loan of items) if (loans.length < count) loans.push(loan.id);
  }
  return loans;
}

export function prepare(issues, returns) {
  const data = { readers: [], copies: [], loans: [] };
  if (issues > 0) {
    data.readers = goodReaders(Math.min(issues, 100));
    data.copies = freeCopies(issues);
    if (data.readers.length === 0 || data.copies.length < issues) {
      fail(`не набрано данных для выдач: читателей ${data.readers.length}, экземпляров ${data.copies.length} из ${issues}`);
    }
  }
  if (returns > 0) {
    data.loans = openLoans(returns);
    if (data.loans.length < returns) fail(`не набрано выдач для возврата: ${data.loans.length} из ${returns}`);
  }
  return data;
}
