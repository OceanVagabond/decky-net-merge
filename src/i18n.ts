export type Locale = "en" | "ru";

export interface Translations {
  locale: Locale;
  statusActive: string;
  statusSingleLink: string;
  statusDisabled: string;
  statusError: string;
  starting: string;
  stopping: string;
  applying: string;
  resetting: string;
  linksCount: (n: number) => string;
  combinedLabel: string;
  singleLinkHint: string;
  waitingAdapters: string;
  netMergeLabel: string;
  autoStartLabel: string;
  autoStartDesc: string;
  sectionAdapters: string;
  adapterPhone: string;
  adapterCooling: (mbps: number) => string;
  adapterOffline: string;
  adapterChecking: string;
  flowsCount: (n: number) => string;
  sectionSettings: string;
  gameModeLabel: string;
  gameModeDesc: string;
  phoneCoolingLabel: string;
  phoneCoolingDesc: string;
  ipv6Label: string;
  ipv6Desc: string;
  ipv6Auto: string;
  ipv6Off: string;
  ipv6On: string;
  ipv6FallbackActive: string;
  ipv6Active: string;
  ipv6Only: string;
  resetRoutesBtn: string;
  resetRoutesDesc: string;
  dismissBtn: string;
  backendError: string;
}

function pluralRu(n: number, one: string, few: string, many: string): string {
  const abs = Math.abs(Math.trunc(n)) % 100;
  const mod10 = abs % 10;
  if (abs >= 11 && abs <= 19) return many;
  if (mod10 === 1) return one;
  if (mod10 >= 2 && mod10 <= 4) return few;
  return many;
}

const en: Translations = {
  locale: "en",
  statusActive: "Active",
  statusSingleLink: "Standby",
  statusDisabled: "Off",
  statusError: "Start failed",
  starting: "Starting...",
  stopping: "Stopping...",
  applying: "Applying...",
  resetting: "Resetting routes...",
  linksCount: (n) => `${n} ${n === 1 ? "link" : "links"}`,
  combinedLabel: "Combined",
  singleLinkHint: "Connect a second link (USB tether or Ethernet) to combine speeds.",
  waitingAdapters: "Scanning network interfaces...",
  netMergeLabel: "Net-Merge",
  autoStartLabel: "Auto-start on boot",
  autoStartDesc: "Enable automatically when SteamOS starts",
  sectionAdapters: "Adapters",
  adapterPhone: "USB",
  adapterCooling: (mbps) => `Cooling ${mbps} Mbit/s`,
  adapterOffline: "No internet",
  adapterChecking: "Checking",
  flowsCount: (n) => `${n} ${n === 1 ? "flow" : "flows"}`,
  sectionSettings: "Settings",
  gameModeLabel: "Game Mode",
  gameModeDesc: "Keep downloads off links carrying games or voice",
  phoneCoolingLabel: "Phone Cooling",
  phoneCoolingDesc: "Throttle phone hotspot after sustained heavy load",
  ipv6Label: "IPv6 Policy",
  ipv6Desc: "Auto falls back to IPv4 if any link lacks IPv6",
  ipv6Auto: "Auto (Recommended)",
  ipv6Off: "Off (IPv4 Only)",
  ipv6On: "Always On",
  ipv6FallbackActive: "IPv4 fallback active",
  ipv6Active: "IPv6 active",
  ipv6Only: "IPv4 only",
  resetRoutesBtn: "Reset Network Routes",
  resetRoutesDesc: "Clean up virtual TUN routes if connectivity stalls",
  dismissBtn: "Dismiss",
  backendError: "Failed to reach plugin backend",
};

const ru: Translations = {
  locale: "ru",
  statusActive: "Активно",
  statusSingleLink: "1 канал",
  statusDisabled: "Отключено",
  statusError: "Ошибка запуска",
  starting: "Запуск...",
  stopping: "Остановка...",
  applying: "Применение...",
  resetting: "Сброс маршрутов...",
  linksCount: (n) => `${n} ${pluralRu(n, "канал", "канала", "каналов")}`,
  combinedLabel: "Суммарно",
  singleLinkHint: "Подключите 2-й канал (USB-модем или Ethernet) для объединения скоростей.",
  waitingAdapters: "Поиск активных интерфейсов...",
  netMergeLabel: "Net-Merge",
  autoStartLabel: "Автозапуск",
  autoStartDesc: "Включать автоматически при запуске SteamOS",
  sectionAdapters: "Адаптеры",
  adapterPhone: "USB",
  adapterCooling: (mbps) => `Охл. ${mbps} Мбит/с`,
  adapterOffline: "Нет сети",
  adapterChecking: "Проверка",
  flowsCount: (n) => `${n} ${pluralRu(n, "поток", "потока", "потоков")}`,
  sectionSettings: "Настройки",
  gameModeLabel: "Game Mode",
  gameModeDesc: "Изолировать игры и голос от тяжёлых загрузок",
  phoneCoolingLabel: "Phone Cooling",
  phoneCoolingDesc: "Снижать нагрузку на хотспот при перегреве",
  ipv6Label: "Режим IPv6",
  ipv6Desc: "Авто переключает на IPv4, если IPv6 есть не везде",
  ipv6Auto: "Авто (Рекомендуется)",
  ipv6Off: "Выкл (Только IPv4)",
  ipv6On: "Всегда вкл",
  ipv6FallbackActive: "Авто-откат на IPv4",
  ipv6Active: "IPv6 активен",
  ipv6Only: "Только IPv4",
  resetRoutesBtn: "Сбросить маршруты",
  resetRoutesDesc: "Очистить виртуальный TUN при сбое сети",
  dismissBtn: "Скрыть",
  backendError: "Не удалось связаться с бэкендом плагина",
};

export function getTranslations(): Translations {
  try {
    const lang = (navigator?.language || "en").toLowerCase();
    if (lang.startsWith("ru")) {
      return ru;
    }
  } catch {
    // ignore
  }
  return en;
}

export function formatUptime(sec: number, locale: Locale = "en"): string {
  const sTotal = Math.max(0, Math.floor(sec));
  const h = Math.floor(sTotal / 3600);
  const m = Math.floor((sTotal % 3600) / 60);
  const s = sTotal % 60;
  if (locale === "ru") {
    if (h > 0) return `${h}ч ${m}м`;
    if (m > 0) return `${m}м`;
    return `${s}с`;
  }
  if (h > 0) return `${h}h ${m}m`;
  if (m > 0) return `${m}m`;
  return `${s}s`;
}

export function formatIpv6State(raw: string, t: Translations): string | null {
  const lower = (raw || "").trim().toLowerCase();
  if (!lower) return null;
  if (lower.includes("fall back") || lower.includes("refused")) {
    return t.ipv6FallbackActive;
  }
  if (lower.startsWith("off")) {
    return t.ipv6Only;
  }
  if (lower.startsWith("on") || lower.includes("allowed") || lower.includes("active")) {
    return t.ipv6Active;
  }
  return null;
}
