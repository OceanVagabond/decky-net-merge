import { useCallback, useEffect, useMemo, useRef, useState } from "react";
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
  FaSnowflake,
  FaWifi,
} from "react-icons/fa";
import { formatUptime, getTranslations } from "./i18n";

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
    return <FaMobileAlt size={13} color="#34d399" />;
  }
  if (adapter.name.toLowerCase().startsWith("wl")) {
    return <FaWifi size={13} color="#60a5fa" />;
  }
  return <FaEthernet size={13} color="#a78bfa" />;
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
  const singleLinkMode = status.active && adapters.length === 1;
  const hasError = !status.active && Boolean(status.last_error);

  const dotColor = hasError
    ? "#f87171"
    : status.active
      ? singleLinkMode
        ? "#fbbf24"
        : "#4ade80"
      : "#64748b";

  const statusHeadline =
    pendingText ??
    (hasError
      ? t.statusError
      : status.active
        ? singleLinkMode
          ? t.statusSingleLink
          : t.statusActive
        : t.statusDisabled);

  return (
    <>
      <PanelSection>
        <PanelSectionRow>
          <div
            style={{
              width: "100%",
              padding: "10px 12px",
              borderRadius: "10px",
              background: hasError
                ? "rgba(239, 68, 68, 0.14)"
                : status.active
                  ? singleLinkMode
                    ? "linear-gradient(135deg, rgba(245,158,11,0.16), rgba(59,130,246,0.08))"
                    : "linear-gradient(135deg, rgba(34,197,94,0.16), rgba(59,130,246,0.10))"
                  : "rgba(255, 255, 255, 0.05)",
              border: hasError
                ? "1px solid rgba(248, 113, 113, 0.4)"
                : status.active
                  ? singleLinkMode
                    ? "1px solid rgba(251, 191, 36, 0.35)"
                    : "1px solid rgba(74, 222, 128, 0.35)"
                  : "1px solid rgba(255, 255, 255, 0.08)",
              display: "flex",
              flexDirection: "column",
              gap: "6px",
              boxSizing: "border-box",
            }}
          >
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
              <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
                <span
                  style={{
                    width: "9px",
                    height: "9px",
                    borderRadius: "50%",
                    backgroundColor: dotColor,
                    boxShadow: status.active || hasError ? `0 0 8px ${dotColor}` : "none",
                    flexShrink: 0,
                  }}
                />
                <span style={{ fontWeight: 600, fontSize: "13px" }}>{statusHeadline}</span>
              </div>
              <span style={{ fontSize: "11px", opacity: 0.75 }}>
                {status.active
                  ? `${t.linksCount(adapters.length)}${
                      status.uptime_sec > 0 ? ` · ${formatUptime(status.uptime_sec)}` : ""
                    }`
                  : t.offBadge}
              </span>
            </div>

            {status.active && (
              <div
                style={{
                  display: "flex",
                  justifyContent: "space-between",
                  alignItems: "center",
                  fontSize: "12px",
                  paddingTop: "5px",
                  borderTop: "1px solid rgba(255,255,255,0.08)",
                }}
              >
                <span style={{ color: "#60a5fa", fontWeight: 600 }}>↓ {totalDown.toFixed(1)} Mbit/s</span>
                <span style={{ color: "#a78bfa", fontWeight: 600 }}>↑ {totalUp.toFixed(1)} Mbit/s</span>
              </div>
            )}

            {status.active && status.ipv6_state && (
              <div style={{ fontSize: "10px", opacity: 0.65 }}>IPv6: {status.ipv6_state}</div>
            )}

            {singleLinkMode && (
              <div
                style={{
                  fontSize: "11px",
                  color: "#fde68a",
                  opacity: 0.9,
                  lineHeight: 1.35,
                  paddingTop: "2px",
                }}
              >
                {t.singleLinkHint}
              </div>
            )}

            {status.last_error && (
              <Focusable
                onActivate={() => void handleDismissError()}
                style={{
                  marginTop: "2px",
                  padding: "6px 8px",
                  borderRadius: "6px",
                  background: "rgba(0, 0, 0, 0.28)",
                  display: "flex",
                  justifyContent: "space-between",
                  alignItems: "center",
                  gap: "8px",
                  cursor: "pointer",
                }}
              >
                <div
                  style={{
                    display: "flex",
                    alignItems: "center",
                    gap: "6px",
                    fontSize: "11px",
                    color: "#fecaca",
                    lineHeight: 1.3,
                    wordBreak: "break-word",
                  }}
                >
                  <FaExclamationTriangle size={11} color="#f87171" style={{ flexShrink: 0 }} />
                  <span>{status.last_error}</span>
                </div>
                <span style={{ fontSize: "10px", opacity: 0.75, flexShrink: 0 }}>{t.dismissBtn}</span>
              </Focusable>
            )}
          </div>
        </PanelSectionRow>

        <PanelSectionRow>
          <ToggleField
            label={t.netMergeLabel}
            description={t.netMergeDesc}
            checked={status.active}
            disabled={isBusy}
            onChange={handleServiceToggle}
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
      </PanelSection>

      {status.active && (
        <PanelSection title={t.sectionAdapters}>
          {adapters.length > 0 ? (
            adapters.map((adapter) => {
              const isPhone = adapter.phone || isPhoneFallback(adapter.name);
              const isCooling = adapter.cool_mbps > 0;
              const isOffline = adapter.state === "no internet";
              const isChecking = adapter.state === "checking";

              return (
                <PanelSectionRow key={adapter.name}>
                  <Focusable
                    onActivate={() => {}}
                    style={{
                      width: "100%",
                      padding: "8px 10px",
                      borderRadius: "8px",
                      background: "rgba(255, 255, 255, 0.06)",
                      border: isOffline
                        ? "1px solid rgba(248, 113, 113, 0.35)"
                        : "1px solid rgba(255, 255, 255, 0.08)",
                      display: "flex",
                      flexDirection: "column",
                      gap: "4px",
                      boxSizing: "border-box",
                    }}
                  >
                    <div
                      style={{
                        display: "flex",
                        justifyContent: "space-between",
                        alignItems: "center",
                        gap: "6px",
                      }}
                    >
                      <div
                        style={{
                          display: "flex",
                          alignItems: "center",
                          gap: "6px",
                          minWidth: 0,
                          flexWrap: "wrap",
                        }}
                      >
                        {getAdapterIcon(adapter)}
                        <strong
                          style={{
                            fontSize: "13px",
                            overflow: "hidden",
                            textOverflow: "ellipsis",
                            whiteSpace: "nowrap",
                          }}
                        >
                          {adapter.name}
                        </strong>

                        {isPhone && (
                          <span
                            style={{
                              fontSize: "9px",
                              fontWeight: 700,
                              padding: "1px 5px",
                              borderRadius: "4px",
                              background: "rgba(52, 211, 153, 0.18)",
                              color: "#6ee7b7",
                              letterSpacing: "0.03em",
                            }}
                          >
                            {t.badgePhone}
                          </span>
                        )}

                        {isCooling && (
                          <span
                            style={{
                              fontSize: "9px",
                              fontWeight: 700,
                              padding: "1px 5px",
                              borderRadius: "4px",
                              background: "rgba(56, 189, 248, 0.2)",
                              color: "#7dd3fc",
                              display: "inline-flex",
                              alignItems: "center",
                              gap: "3px",
                            }}
                          >
                            <FaSnowflake size={8} />
                            {t.badgeCooling(adapter.cool_mbps)}
                          </span>
                        )}

                        {isOffline && (
                          <span
                            style={{
                              fontSize: "9px",
                              fontWeight: 700,
                              padding: "1px 5px",
                              borderRadius: "4px",
                              background: "rgba(248, 113, 113, 0.2)",
                              color: "#fca5a5",
                            }}
                          >
                            {t.badgeOffline}
                          </span>
                        )}

                        {isChecking && (
                          <span
                            style={{
                              fontSize: "9px",
                              fontWeight: 600,
                              padding: "1px 5px",
                              borderRadius: "4px",
                              background: "rgba(255, 255, 255, 0.1)",
                              opacity: 0.75,
                            }}
                          >
                            {t.badgeChecking}
                          </span>
                        )}
                      </div>

                      <span
                        style={{
                          fontSize: "11px",
                          padding: "1px 6px",
                          borderRadius: "4px",
                          background: "rgba(255, 255, 255, 0.1)",
                          opacity: 0.85,
                          flexShrink: 0,
                        }}
                      >
                        {t.flowsCount(adapter.active_flows)}
                      </span>
                    </div>

                    <div
                      style={{
                        display: "flex",
                        justifyContent: "space-between",
                        fontSize: "12px",
                        opacity: 0.9,
                      }}
                    >
                      <span style={{ color: "#93c5fd" }}>↓ {Number(adapter.down_mbps ?? 0).toFixed(1)} Mbit/s</span>
                      <span style={{ color: "#c4b5fd" }}>↑ {Number(adapter.up_mbps ?? 0).toFixed(1)} Mbit/s</span>
                    </div>
                  </Focusable>
                </PanelSectionRow>
              );
            })
          ) : (
            <PanelSectionRow>
              <div style={{ fontSize: "12px", opacity: 0.65, textAlign: "center", padding: "6px", width: "100%" }}>
                {t.waitingAdapters}
              </div>
            </PanelSectionRow>
          )}
        </PanelSection>
      )}

      <PanelSection title={t.sectionModes}>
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
            description={t.ipv6Desc}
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
