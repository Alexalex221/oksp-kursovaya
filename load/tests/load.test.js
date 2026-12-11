// Нагрузочный тест: одна ступень открытой нагрузки в одном из двух сценариев.
//   -e SCENARIO=mixed  смешанный: операции по весам профиля
//   -e SCENARIO=heavy  одиночный: только самая тяжёлая операция этапа 1, журнал выдач
//   -e RATE=64         частота, запросов в секунду
//   -e DURATION=30s    длительность ступени
import { DURATION, RATE, SCENARIO, durationSeconds } from "../config.js";
import { login, useSession } from "../flows/auth.js";
import { prepare } from "../flows/pairs.js";
import { bookFile, librarianStep, loans, writesNeeded } from "../scenarios/profile.js";

const step = (exec) => ({
  executor: "constant-arrival-rate", // открытая модель: темп не зависит от ответов
  exec,
  rate: RATE,
  timeUnit: "1s",
  duration: DURATION,
  preAllocatedVUs: Math.max(20, RATE * 4),
  maxVUs: Math.max(100, RATE * 20),
});

const SCENARIOS = { mixed: step("mixed"), heavy: step("heavy"), files: step("files") };

export const options = {
  scenarios: { [SCENARIO]: SCENARIOS[SCENARIO] },
  thresholds: {
    // порог един для всех: p95 меньше 500 мс, ошибок меньше 1 %;
    // вход и подготовка из setup() тега profile не имеют и в выборку не входят
    "http_req_duration{profile:librarian}": ["p(95)<500"],
    "http_req_failed{profile:librarian}": ["rate<0.01"],
  },
  summaryTrendStats: ["avg", "med", "p(90)", "p(95)", "max"],
};

export function setup() {
  const session = login(); // вход один раз до нагрузки
  if (SCENARIO !== "mixed") return session;
  const need = writesNeeded(RATE, durationSeconds());
  return { ...session, ...prepare(need.issues, need.returns) };
}

export function mixed(data) {
  useSession(data);
  librarianStep(data);
}

export function heavy(data) {
  useSession(data);
  loans();
}

export function files(data) {
  useSession(data);
  bookFile();
}
