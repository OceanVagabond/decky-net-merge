export type Locale = "en" | "ru";

export interface Translations {
  statusActive: string;
  statusSingleLink: string;
  statusDisabled: string;
  statusError: string;
  starting: string;
  stopping: string;
  applying: string;
  resetting: string;
  linksCount: (n: number) => string;
  offBadge: string;
  singleLinkHint: string;
  waitingAdapters: string;
  netMergeLabel: string;
  netMergeDesc: string;
  autoStartLabel: string;
  autoStartDesc: string;
  sectionAdapters: string;
  badgePhone: string;
  badgeCooling: (mbps: number) => string;
  badgeOffline: string;
  badgeChecking: string;
  flowsCount: (n: number) => string;
  sectionModes: string;
  gameModeLabel: string;
  gameModeDesc: string;
  phoneCoolingLabel: string;
  phoneCoolingDesc: string;
  ipv6Label: string;
  ipv6Desc: string;
  ipv6Auto: string;
  ipv6Off: string;
  ipv6On: string;
  resetRoutesBtn: string;
  resetRoutesDesc: string;
  dismissBtn: string;
  backendError: string;
}

const en: Translations = {
  statusActive: "Merging Active",
  statusSingleLink: "Standby (1 Link)",
  statusDisabled: "Disabled",
  statusError: "Start Failed",
  starting: "Starting...",
  stopping: "Stopping...",
  applying: "Applying...",
  resetting: "Resetting routes...",
  linksCount: (n) => `${n} ${n === 1 ? "link" : "links"}`,
  offBadge: "OFF",
  singleLinkHint: "Connect a 2nd link (USB tether, Wi-Fi, or Ethernet) to combine speeds.",
  waitingAdapters: "Scanning network interfaces...",
  netMergeLabel: "Net-Merge",
  netMergeDesc: "Combine all active internet connections",
  autoStartLabel: "Auto-start on Boot",
  autoStartDesc: "Enable automatically when SteamOS starts",
  sectionAdapters: "Active Adapters",
  badgePhone: "PHONE",
  badgeCooling: (mbps) => `COOL ${mbps}M`,
  badgeOffline: "NO NET",
  badgeChecking: "CHECK",
  flowsCount: (n) => `flows: ${n}`,
  sectionModes: "Modes & Network",
  gameModeLabel: "Game Mode",
  gameModeDesc: "Keep downloads off links carrying games or voice",
  phoneCoolingLabel: "Phone Cooling",
  phoneCoolingDesc: "Throttle phone hotspot after sustained heavy load",
  ipv6Label: "IPv6 Policy",
  ipv6Desc: "Auto falls back to IPv4 if any link lacks IPv6",
  ipv6Auto: "Auto (Recommended)",
  ipv6Off: "Off (IPv4 Only)",
  ipv6On: "Always On",
  resetRoutesBtn: "Reset Network Routes",
  resetRoutesDesc: "Clean up virtual TUN routes if connectivity stalls",
  dismissBtn: "Dismiss",
  backendError: "Failed to reach plugin backend",
};

const ru: Translations = {
  statusActive: "Агрегация активна",
  statusSingleLink: "Ожидание 2-го канала",
  statusDisabled: "Отключено",
  statusError: "Ошибка запуска",
  starting: "Запуск...",
  stopping: "Остановка...",
  applying: "Применение...",
  resetting: "Сброс маршрутов...",
  linksCount: (n) => `${n} кан.`,
  offBadge: "ВЫКЛ",
  singleLinkHint: "Подключите 2-й канал (USB-модем, Wi-Fi или Ethernet) для сложения скоростей.",
  waitingAdapters: "Поиск активных интерфейсов...",
  netMergeLabel: "Net-Merge",
  netMergeDesc: "Системное объединение интернет-каналов",
  autoStartLabel: "Автозапуск",
  autoStartDesc: "Включать автоматически при запуске SteamOS",
  sectionAdapters: "Активные адаптеры",
  badgePhone: "МОДЕМ",
  badgeCooling: (mbps) => `ОХЛ. ${mbps}М`,
  badgeOffline: "НЕТ СЕТИ",
  badgeChecking: "ПРОВЕРКА",
  flowsCount: (n) => `потоков: ${n}`,
  sectionModes: "Режимы и сеть",
  gameModeLabel: "Game Mode",
  gameModeDesc: "Изолировать игры и голос от тяжёлых загрузок",
  phoneCoolingLabel: "Phone Cooling",
  phoneCoolingDesc: "Снижать нагрузку на хотспот при перегреве",
  ipv6Label: "Режим IPv6",
  ipv6Desc: "Авто переключает на IPv4, если IPv6 есть не везде",
  ipv6Auto: "Авто (Рекомендуется)",
  ipv6Off: "Выкл (Только IPv4)",
  ipv6On: "Всегда вкл",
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

export function formatUptime(sec: number): string {
  if (sec <= 0) return "0s";
  const h = Math.floor(sec / 3600);
  const m = Math.floor((sec % 3600) / 60);
  const s = sec % 60;
  if (h > 0) return `${h}h ${m}m`;
  if (m > 0) return `${m}m`;
  return `${s}s`;
}
