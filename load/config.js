// Общие параметры нагрузочных тестов k6. Частота и длительность ступени
// задаются при запуске, без правки исходников:
//   docker compose run --rm k6 run -e SCENARIO=mixed -e RATE=64 -e DURATION=30s /load/tests/load.test.js

export const BASE = __ENV.BASE || "http://api:8000";
export const STORAGE = __ENV.STORAGE || "http://storage:9000";

// Все испытания идут под одной учётной записью — той же, что и замеры этапа 1.
export const USER = __ENV.USER || "librarian";
export const PASSWORD = __ENV.PASSWORD || "librarian";

// Ступень открытой нагрузки: RATE запросов в секунду в течение DURATION.
export const SCENARIO = __ENV.SCENARIO || "mixed"; // mixed — смешанный, heavy — самая тяжёлая операция
export const RATE = Number(__ENV.RATE || 2);
export const DURATION = __ENV.DURATION || "30s";

// Длительность ступени в секундах: из неё считается, сколько данных подготовить.
export function durationSeconds(value = DURATION) {
  const m = /^(\d+)(s|m)$/.exec(value);
  if (!m) throw new Error(`DURATION: ожидается вид 30s или 1m, получено ${value}`);
  return Number(m[1]) * (m[2] === "m" ? 60 : 1);
}
