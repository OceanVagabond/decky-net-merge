import { CSSProperties, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { addEventListener, callable, removeEventListener } from "@decky/api";
import {
  ButtonItem,
  definePlugin,
  DropdownItem,
  Focusable,
  PanelSection,
  PanelSectionRow,
  staticClasses,
  ToggleField,
} from "@decky/ui";
import {
  FaExclamationTriangle,
  FaEthernet,
  FaMobileAlt,
  FaNetworkWired,
  FaWifi,
} from "react-icons/fa";
import { formatIpv6State, formatUptime, getTranslations } from "./i18n";

type IPv6Mode = "auto" | "off" | "on";
type SettingKey = "game_mode" | "phone_cooling" | "ipv6" | "auto_start";

interface AdapterInfo {
  name: string;
  ip: string;
  state: string;
  state6: string;
  down_mbps: number;
  up_mbps: number;
  merged_mbps: number;
  active_flows: number;
  total_flows: number;
  weight: number;
  phone: boolean;
  cool_mbps: number;
  limit_mbps: number;
}

interface NetMergeStatus {
  active: boolean;
  uptime_sec: number;
  ipv6_state: string;
  game_mode: boolean;
  phone_cooling: boolean;
  ipv6: IPv6Mode;
  auto_start: boolean;
  adapters: AdapterInfo[];
  last_error: string | null;
}

const COLORS = {
  textPrimary: "#ffffff",
  textBody: "#dcdedf",
  textMuted: "#8b929a",
  surface: "rgba(255, 255, 255, 0.06)",
  divider: "rgba(255, 255, 255, 0.08)",
  track: "rgba(255, 255, 255, 0.10)",
  statusActive: "#59bf40",
  statusStandby: "#d9a441",
  statusError: "#d9534f",
  statusOff: "#67707b",
  steamBlue: "#1a9fff",
  errorBg: "rgba(217, 83, 79, 0.14)",
} as const;

const TABULAR_NUMS: CSSProperties = {
  fontVariantNumeric: "tabular-nums",
};

const getStatus = callable<[], NetMergeStatus>("get_status");
const setServiceState = callable<[enable: boolean], NetMergeStatus>("set_service_state");
const updateSetting = callable<[key: SettingKey, value: boolean | string], NetMergeStatus>("update_setting");
const resetRoutes = callable<[], NetMergeStatus>("reset_routes");
const dismissError = callable<[], NetMergeStatus>("dismiss_error");

const INITIAL_STATUS: NetMergeStatus = {
  active: false,
  uptime_sec: 0,
  ipv6_state: "",
  game_mode: false,
  phone_cooling: false,
  ipv6: "auto",
  auto_start: false,
  adapters: [],
  last_error: null,
};

function normalizeStatus(raw: unknown, fallback: NetMergeStatus): NetMergeStatus {
  if (!raw || typeof raw !== "object") {
    return fallback;
  }
  const obj = raw as Partial<NetMergeStatus>;
  const ipv6: IPv6Mode = obj.ipv6 === "off" || obj.ipv6 === "on" || obj.ipv6 === "auto" ? obj.ipv6 : fallback.ipv6;
  return {
    active: typeof obj.active === "boolean" ? obj.active : Boolean(obj.active),
    uptime_sec: typeof obj.uptime_sec === "number" && Number.isFinite(obj.uptime_sec) ? obj.uptime_sec : 0,
    ipv6_state: typeof obj.ipv6_state === "string" ? obj.ipv6_state : "",
    game_mode: Boolean(obj.game_mode),
    phone_cooling: Boolean(obj.phone_cooling),
    ipv6,
    auto_start: Boolean(obj.auto_start),
    adapters: Array.isArray(obj.adapters) ? obj.adapters : [],
    last_error: typeof obj.last_error === "string" && obj.last_error ? obj.last_error : null,
  };
}

function isPhoneFallback(name: string): boolean {
  const lower = name.toLowerCase();
  return (
    lower.startsWith("usb") ||
    lower.startsWith("rndis") ||
    lower.startsWith("wwan") ||
    lower.startsWith("iph")
  );
}

function getAdapterIcon(adapter: AdapterInfo) {
  if (adapter.phone || isPhoneFallback(adapter.name)) {
    return <FaMobileAlt size={13} color={COLORS.textBody} style={{ flexShrink: 0 }} />;
  }
  if (adapter.name.toLowerCase().startsWith("wl")) {
    return <FaWifi size={13} color={COLORS.textBody} style={{ flexShrink: 0 }} />;
  }
  return <FaEthernet size={13} color={COLORS.textBody} style={{ flexShrink: 0 }} />;
}

function StatusDot({ color }: { color: string }) {
  return (
    <span
      style={{
        display: "inline-block",
        width: "6px",
        height: "6px",
        borderRadius: "50%",
        backgroundColor: color,
        flexShrink: 0,
      }}
    />
  );
}

function Content() {
  const t = useMemo(() => getTranslations(), []);
  const [status, setStatus] = useState<NetMergeStatus>(INITIAL_STATUS);
  const [pendingText, setPendingText] = useState<string | null>(null);

  const mountedRef = useRef<boolean>(true);
  const busyRef = useRef<boolean>(false);
  const reqSeqRef = useRef<number>(0);

  const isBusy = pendingText !== null;

  const refreshStatus = useCallback(async () => {
    if (busyRef.current) return;
    const seq = ++reqSeqRef.current;
    try {
      const res = await getStatus();
      if (mountedRef.current && !busyRef.current && seq === reqSeqRef.current) {
        setStatus((prev) => normalizeStatus(res, prev));
      }
    } catch {
      // Avoid overwriting live state on transient poll hiccup
    }
  }, []);

  useEffect(() => {
    mountedRef.current = true;
    refreshStatus();
    const timer = setInterval(refreshStatus, 2000);

    const onCrash = (errMsg: string) => {
      if (!mountedRef.current) return;
      setStatus((prev) => ({
        ...prev,
        active: false,
        adapters: [],
        last_error: errMsg || prev.last_error,
      }));
    };
    addEventListener<[string]>("net_merge_crashed", onCrash);

    return () => {
      mountedRef.current = false;
      clearInterval(timer);
      removeEventListener<[string]>("net_merge_crashed", onCrash);
    };
  }, [refreshStatus]);

  const runExclusive = async (label: string, action: () => Promise<NetMergeStatus>, onFailure?: () => void) => {
    if (busyRef.current) return;
    busyRef.current = true;
    reqSeqRef.current += 1;
    setPendingText(label);

    try {
      const next = await action();
      if (mountedRef.current) {
        setStatus((prev) => normalizeStatus(next, prev));
      }
    } catch {
      if (mountedRef.current) {
        try {
          const fallback = await getStatus();
          if (mountedRef.current) setStatus((prev) => normalizeStatus(fallback, prev));
        } catch {
          if (onFailure) {
            onFailure();
          } else {
            setStatus((prev) => ({ ...prev, last_error: t.backendError }));
          }
        }
      }
    } finally {
      busyRef.current = false;
      if (mountedRef.current) {
        setPendingText(null);
      }
    }
  };

  const handleServiceToggle = (checked: boolean) => {
    if (busyRef.current) return;
    setStatus((prev) => ({
      ...prev,
      active: checked,
      last_error: null,
      adapters: checked ? prev.adapters : [],
    }));
    void runExclusive(
      checked ? t.starting : t.stopping,
      () => setServiceState(checked),
      () => setStatus((prev) => ({ ...prev, active: !checked, last_error: t.backendError })),
    );
  };

  const handleSettingChange = (key: SettingKey, value: boolean | IPv6Mode) => {
    if (busyRef.current) return;
    setStatus((prev) => ({ ...prev, [key]: value }));
    void runExclusive(t.applying, () => updateSetting(key, value));
  };

  const handleResetRoutes = () => {
    void runExclusive(t.resetting, () => resetRoutes());
  };

  const handleDismissError = async () => {
    setStatus((prev) => ({ ...prev, last_error: null }));
    try {
      const next = await dismissError();
      if (mountedRef.current && !busyRef.current) {
        setStatus((prev) => normalizeStatus(next, prev));
      }
    } catch {
      // ignore
    }
  };

  const adapters = Array.isArray(status.adapters) ? status.adapters : [];
  const totalDown = adapters.reduce((acc, a) => acc + (Number(a.down_mbps) || 0), 0);
  const totalUp = adapters.reduce((acc, a) => acc + (Number(a.up_mbps) || 0), 0);
  const multiLinkMode = status.active && adapters.length > 1;
  const singleLinkMode = status.active && adapters.length === 1;
  const hasError = !status.active && Boolean(status.last_error);

  const dotColor = hasError
    ? COLORS.statusError
    : status.active
      ? singleLinkMode
        ? COLORS.statusStandby
        : COLORS.statusActive
      : COLORS.statusOff;

  const statusParts: string[] = [];
  if (pendingText) {
    statusParts.push(pendingText);
  } else if (hasError) {
    statusParts.push(t.statusError);
  } else if (status.active) {
    statusParts.push(singleLinkMode ? t.statusSingleLink : t.statusActive);
    if (!singleLinkMode) {
      statusParts.push(t.linksCount(adapters.length));
    }
    if (status.uptime_sec > 0) {
      statusParts.push(formatUptime(status.uptime_sec, t.locale));
    }
  } else {
    statusParts.push(t.statusDisabled);
  }

  const ipv6StatusHint = status.active ? formatIpv6State(status.ipv6_state, t) : null;
  const totalWeight = adapters.reduce((acc, a) => acc + Math.max(0.05, Number(a.weight) || 0), 0);

  return (
    <>
      <PanelSection>
        <PanelSectionRow>
          <ToggleField
            label={t.netMergeLabel}
            description={
              <span
                style={{
                  display: "inline-flex",
                  alignItems: "center",
                  gap: "6px",
                  ...TABULAR_NUMS,
                }}
              >
                <StatusDot color={dotColor} />
                <span>{statusParts.join(" · ")}</span>
              </span>
            }
            checked={status.active}
            disabled={isBusy}
            onChange={handleServiceToggle}
          />
        </PanelSectionRow>

        {status.last_error && (
          <PanelSectionRow>
            <Focusable
              onActivate={() => void handleDismissError()}
              onClick={() => void handleDismissError()}
              style={{
                width: "100%",
                padding: "8px 10px",
                borderRadius: "4px",
                borderLeft: `3px solid ${COLORS.statusError}`,
                background: COLORS.errorBg,
                display: "flex",
                justifyContent: "space-between",
                alignItems: "center",
                gap: "8px",
                boxSizing: "border-box",
                cursor: "pointer",
              }}
            >
              <div
                style={{
                  display: "flex",
                  alignItems: "center",
                  gap: "8px",
                  fontSize: "12px",
                  color: COLORS.textBody,
                  lineHeight: 1.35,
                  wordBreak: "break-word",
                }}
              >
                <FaExclamationTriangle size={12} color={COLORS.statusError} style={{ flexShrink: 0 }} />
                <span>{status.last_error}</span>
              </div>
              <span style={{ fontSize: "11px", color: COLORS.textMuted, flexShrink: 0 }}>
                {t.dismissBtn}
              </span>
            </Focusable>
          </PanelSectionRow>
        )}

        {multiLinkMode && (
          <PanelSectionRow>
            <div
              style={{
                width: "100%",
                padding: "8px 12px",
                borderRadius: "4px",
                background: COLORS.surface,
                display: "flex",
                justifyContent: "space-between",
                alignItems: "baseline",
                gap: "8px",
                boxSizing: "border-box",
                ...TABULAR_NUMS,
              }}
            >
              <span style={{ fontSize: "11px", color: COLORS.textMuted }}>{t.combinedLabel}</span>
              <span style={{ fontSize: "13px", color: COLORS.textPrimary, fontWeight: 600 }}>
                <span style={{ color: COLORS.textMuted, fontWeight: 400 }}>↓ </span>
                {totalDown.toFixed(1)}
                <span style={{ color: COLORS.textMuted, fontWeight: 400 }}> · ↑ </span>
                {totalUp.toFixed(1)}
                <span style={{ fontSize: "11px", color: COLORS.textMuted, fontWeight: 400 }}> Mbit/s</span>
              </span>
            </div>
          </PanelSectionRow>
        )}
      </PanelSection>

      {status.active && (
        <PanelSection title={t.sectionAdapters}>
          {adapters.length > 0 ? (
            <>
              {adapters.map((adapter, idx) => {
                const isPhone = adapter.phone || isPhoneFallback(adapter.name);
                const isCooling = adapter.cool_mbps > 0;
                const isOffline = adapter.state === "no internet";
                const isChecking = adapter.state === "checking";
                const sharePct = Math.round((Math.max(0.05, Number(adapter.weight) || 0) / (totalWeight || 1)) * 100);

                return (
                  <PanelSectionRow key={adapter.name || idx}>
                    <div
                      style={{
                        width: "100%",
                        padding: "10px 12px",
                        borderRadius: "4px",
                        background: COLORS.surface,
                        display: "flex",
                        flexDirection: "column",
                        gap: "6px",
                        boxSizing: "border-box",
                      }}
                    >
                      <div
                        style={{
                          display: "flex",
                          justifyContent: "space-between",
                          alignItems: "center",
                          gap: "8px",
                        }}
                      >
                        <div
                          style={{
                            display: "flex",
                            alignItems: "center",
                            gap: "7px",
                            minWidth: 0,
                          }}
                        >
                          {getAdapterIcon(adapter)}
                          <span
                            style={{
                              fontSize: "14px",
                              fontWeight: 600,
                              color: COLORS.textPrimary,
                              overflow: "hidden",
                              textOverflow: "ellipsis",
                              whiteSpace: "nowrap",
                            }}
                          >
                            {adapter.name}
                          </span>
                          {isPhone && (
                            <span style={{ fontSize: "11px", color: COLORS.textMuted, flexShrink: 0 }}>
                              {t.adapterPhone}
                            </span>
                          )}
                          {(isOffline || isChecking) && (
                            <StatusDot color={isOffline ? COLORS.statusError : COLORS.statusStandby} />
                          )}
                        </div>

                        {adapter.ip && (
                          <span
                            style={{
                              fontSize: "11px",
                              color: COLORS.textMuted,
                              flexShrink: 0,
                              ...TABULAR_NUMS,
                            }}
                          >
                            {adapter.ip}
                          </span>
                        )}
                      </div>

                      <div
                        style={{
                          display: "flex",
                          justifyContent: "space-between",
                          alignItems: "baseline",
                          gap: "8px",
                          paddingTop: "6px",
                          borderTop: `1px solid ${COLORS.divider}`,
                          ...TABULAR_NUMS,
                        }}
                      >
                        <span style={{ fontSize: "12px", color: COLORS.textBody, fontWeight: 500 }}>
                          <span style={{ color: COLORS.textMuted, fontWeight: 400 }}>↓ </span>
                          {Number(adapter.down_mbps ?? 0).toFixed(1)}
                          <span style={{ color: COLORS.textMuted, fontWeight: 400 }}> · ↑ </span>
                          {Number(adapter.up_mbps ?? 0).toFixed(1)}
                          <span style={{ fontSize: "10px", color: COLORS.textMuted, fontWeight: 400 }}> Mbit/s</span>
                        </span>

                        <span
                          style={{
                            fontSize: "11px",
                            color: isOffline
                              ? COLORS.statusError
                              : isCooling
                                ? COLORS.statusStandby
                                : COLORS.textMuted,
                            flexShrink: 0,
                          }}
                        >
                          {isOffline
                            ? t.adapterOffline
                            : isChecking
                              ? t.adapterChecking
                              : isCooling
                                ? t.adapterCooling(adapter.cool_mbps)
                                : t.flowsCount(adapter.active_flows)}
                        </span>
                      </div>

                      {multiLinkMode && (
                        <div
                          style={{
                            width: "100%",
                            height: "3px",
                            borderRadius: "2px",
                            background: COLORS.track,
                            overflow: "hidden",
                          }}
                        >
                          <div
                            style={{
                              width: `${Math.max(4, Math.min(100, sharePct))}%`,
                              height: "100%",
                              background: COLORS.steamBlue,
                            }}
                          />
                        </div>
                      )}
                    </div>
                  </PanelSectionRow>
                );
              })}

              {singleLinkMode && (
                <PanelSectionRow>
                  <div
                    style={{
                      width: "100%",
                      fontSize: "11px",
                      fontWeight: 400,
                      color: COLORS.textMuted,
                      lineHeight: 1.4,
                      paddingTop: "2px",
                      boxSizing: "border-box",
                    }}
                  >
                    {t.singleLinkHint}
                  </div>
                </PanelSectionRow>
              )}
            </>
          ) : (
            <PanelSectionRow>
              <div style={{ fontSize: "12px", color: COLORS.textMuted, padding: "4px 0" }}>
                {t.waitingAdapters}
              </div>
            </PanelSectionRow>
          )}
        </PanelSection>
      )}

      <PanelSection title={t.sectionSettings}>
        <PanelSectionRow>
          <ToggleField
            label={t.gameModeLabel}
            description={t.gameModeDesc}
            checked={status.game_mode}
            disabled={isBusy}
            onChange={(val) => handleSettingChange("game_mode", val)}
          />
        </PanelSectionRow>

        <PanelSectionRow>
          <ToggleField
            label={t.phoneCoolingLabel}
            description={t.phoneCoolingDesc}
            checked={status.phone_cooling}
            disabled={isBusy}
            onChange={(val) => handleSettingChange("phone_cooling", val)}
          />
        </PanelSectionRow>

        <PanelSectionRow>
          <DropdownItem
            label={t.ipv6Label}
            description={ipv6StatusHint ?? t.ipv6Desc}
            rgOptions={[
              { data: "auto", label: t.ipv6Auto },
              { data: "off", label: t.ipv6Off },
              { data: "on", label: t.ipv6On },
            ]}
            selectedOption={status.ipv6}
            disabled={isBusy}
            onChange={(opt) => handleSettingChange("ipv6", opt.data as IPv6Mode)}
          />
        </PanelSectionRow>

        <PanelSectionRow>
          <ToggleField
            label={t.autoStartLabel}
            description={t.autoStartDesc}
            checked={status.auto_start}
            disabled={isBusy}
            onChange={(val) => handleSettingChange("auto_start", val)}
          />
        </PanelSectionRow>

        <PanelSectionRow>
          <ButtonItem
            layout="below"
            description={t.resetRoutesDesc}
            disabled={isBusy}
            onClick={handleResetRoutes}
          >
            {t.resetRoutesBtn}
          </ButtonItem>
        </PanelSectionRow>
      </PanelSection>
    </>
  );
}

export default definePlugin(() => {
  return {
    name: "Net-Merge",
    titleView: <div className={staticClasses.Title}>Net-Merge</div>,
    content: <Content />,
    icon: <FaNetworkWired />,
  };
});
