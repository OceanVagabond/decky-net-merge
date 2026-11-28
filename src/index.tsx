import { CSSProperties, useEffect, useMemo, useRef, useState } from "react";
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
  FaEthernet,
  FaExclamationTriangle,
  FaMobileAlt,
  FaNetworkWired,
  FaWifi,
} from "react-icons/fa";
import { formatIpv6State, formatUptime, getTranslations, Translations } from "./i18n";

type IPv6Mode = "auto" | "off" | "on";
type SettingKey = "game_mode" | "phone_cooling" | "ipv6" | "auto_start";

interface AdapterInfo {
  name: string;
  ip: string;
  state: string;
  down_mbps: number;
  up_mbps: number;
  active_flows: number;
  weight: number;
  phone: boolean;
  cool_mbps: number;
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

const C = {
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

const S: Record<string, CSSProperties> = {
  tabular: { fontVariantNumeric: "tabular-nums" },
  toggleDesc: { display: "inline-flex", alignItems: "center", gap: "6px", fontVariantNumeric: "tabular-nums" },
  errorBox: {
    width: "100%",
    padding: "8px 10px",
    borderRadius: "4px",
    borderLeft: `3px solid ${C.statusError}`,
    background: C.errorBg,
    display: "flex",
    justifyContent: "space-between",
    alignItems: "center",
    gap: "8px",
    boxSizing: "border-box",
    cursor: "pointer",
  },
  errorText: {
    display: "flex",
    alignItems: "center",
    gap: "8px",
    fontSize: "12px",
    color: C.textBody,
    lineHeight: 1.35,
    wordBreak: "break-word",
  },
  combinedBar: {
    width: "100%",
    padding: "8px 12px",
    borderRadius: "4px",
    background: C.surface,
    display: "flex",
    justifyContent: "space-between",
    alignItems: "baseline",
    gap: "8px",
    boxSizing: "border-box",
    fontVariantNumeric: "tabular-nums",
  },
  card: {
    width: "100%",
    padding: "10px 12px",
    borderRadius: "4px",
    background: C.surface,
    display: "flex",
    flexDirection: "column",
    gap: "6px",
    boxSizing: "border-box",
  },
  rowBetween: { display: "flex", justifyContent: "space-between", alignItems: "center", gap: "8px" },
  cardHeaderLeft: { display: "flex", alignItems: "center", gap: "7px", minWidth: 0 },
  adapterName: {
    fontSize: "14px",
    fontWeight: 600,
    color: C.textPrimary,
    overflow: "hidden",
    textOverflow: "ellipsis",
    whiteSpace: "nowrap",
  },
  metricsRow: {
    display: "flex",
    justifyContent: "space-between",
    alignItems: "baseline",
    gap: "8px",
    paddingTop: "6px",
    borderTop: `1px solid ${C.divider}`,
    fontVariantNumeric: "tabular-nums",
  },
  weightTrack: { width: "100%", height: "3px", borderRadius: "2px", background: C.track, overflow: "hidden" },
  hint: { width: "100%", fontSize: "11px", color: C.textMuted, lineHeight: 1.4, paddingTop: "2px" },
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

const isPhoneIface = (a: AdapterInfo) => a.phone || /^(usb|rndis|wwan|iph)/i.test(a.name);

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

function SpeedValue({ down, up, large }: { down: number; up: number; large?: boolean }) {
  return (
    <span style={{ fontSize: large ? "13px" : "12px", color: large ? C.textPrimary : C.textBody, fontWeight: large ? 600 : 500 }}>
      <span style={{ color: C.textMuted, fontWeight: 400 }}>↓ </span>
      {down.toFixed(1)}
      <span style={{ color: C.textMuted, fontWeight: 400 }}> · ↑ </span>
      {up.toFixed(1)}
      <span style={{ fontSize: large ? "11px" : "10px", color: C.textMuted, fontWeight: 400 }}> Mbit/s</span>
    </span>
  );
}

function AdapterCard({
  adapter,
  totalWeight,
  multiLink,
  t,
}: {
  adapter: AdapterInfo;
  totalWeight: number;
  multiLink: boolean;
  t: Translations;
}) {
  const isPhone = isPhoneIface(adapter);
  const isCooling = adapter.cool_mbps > 0;
  const isOffline = adapter.state === "no internet";
  const isChecking = adapter.state === "checking";
  const activeWeight = isOffline || adapter.weight <= 0 ? 0 : adapter.weight;
  const barWidth =
    activeWeight > 0 && totalWeight > 0
      ? Math.max(4, Math.min(100, Math.round((activeWeight / totalWeight) * 100)))
      : 0;
  const Icon = isPhone ? FaMobileAlt : adapter.name.toLowerCase().startsWith("wl") ? FaWifi : FaEthernet;
  const badgeColor = isOffline ? C.statusError : isCooling ? C.statusStandby : C.textMuted;
  const badgeText = isOffline
    ? t.adapterOffline
    : isChecking
      ? t.adapterChecking
      : isCooling
        ? t.adapterCooling(adapter.cool_mbps)
        : t.flowsCount(adapter.active_flows);

  return (
    <div style={S.card}>
      <div style={S.rowBetween}>
        <div style={S.cardHeaderLeft}>
          <Icon size={13} color={C.textBody} style={{ flexShrink: 0 }} />
          <span style={S.adapterName}>{adapter.name}</span>
          {isPhone && <span style={{ fontSize: "11px", color: C.textMuted, flexShrink: 0 }}>{t.adapterPhone}</span>}
          {(isOffline || isChecking) && <StatusDot color={isOffline ? C.statusError : C.statusStandby} />}
        </div>
        {adapter.ip && <span style={{ fontSize: "11px", color: C.textMuted, flexShrink: 0, ...S.tabular }}>{adapter.ip}</span>}
      </div>

      <div style={S.metricsRow}>
        <SpeedValue down={adapter.down_mbps} up={adapter.up_mbps} />
        <span style={{ fontSize: "11px", color: badgeColor, flexShrink: 0 }}>{badgeText}</span>
      </div>

      {multiLink && (
        <div style={S.weightTrack}>
          <div style={{ width: `${barWidth}%`, height: "100%", background: C.steamBlue }} />
        </div>
      )}
    </div>
  );
}

function Content() {
  const t = useMemo(() => getTranslations(), []);
  const [status, setStatus] = useState<NetMergeStatus>(INITIAL_STATUS);
  const [pendingText, setPendingText] = useState<string | null>(null);
  const busyRef = useRef<boolean>(false);
  const isBusy = pendingText !== null;

  useEffect(() => {
    let active = true;

    const poll = async () => {
      if (busyRef.current) return;
      try {
        const res = await getStatus();
        if (!active || busyRef.current) return;
        if (res) setStatus({ ...INITIAL_STATUS, ...res });
      } catch {
        // Ignore transient poll errors
      }
    };

    void poll();
    const timer = setInterval(() => void poll(), 2000);

    const onCrash = (errMsg: string) => {
      if (!active) return;
      setStatus((prev) => ({ ...prev, active: false, adapters: [], last_error: errMsg || prev.last_error }));
    };
    addEventListener<[string]>("net_merge_crashed", onCrash);

    return () => {
      active = false;
      clearInterval(timer);
      removeEventListener<[string]>("net_merge_crashed", onCrash);
    };
  }, []);

  const runExclusive = async (
    label: string,
    action: () => Promise<NetMergeStatus>,
    onFailure?: () => void,
  ) => {
    if (busyRef.current) return;
    busyRef.current = true;
    setPendingText(label);
    try {
      const next = await action();
      if (next) setStatus({ ...INITIAL_STATUS, ...next });
    } catch {
      if (onFailure) onFailure();
      else setStatus((prev) => ({ ...prev, last_error: t.backendError }));
    } finally {
      busyRef.current = false;
      setPendingText(null);
    }
  };

  const handleServiceToggle = (checked: boolean) => {
    if (busyRef.current) return;
    setStatus((prev) => ({ ...prev, active: checked, last_error: null, adapters: checked ? prev.adapters : [] }));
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

  const handleDismissError = async () => {
    setStatus((prev) => ({ ...prev, last_error: null }));
    try {
      const next = await dismissError();
      if (!busyRef.current && next) setStatus({ ...INITIAL_STATUS, ...next });
    } catch {
      // Ignore
    }
  };

  const { adapters } = status;
  const totalDown = adapters.reduce((s, a) => s + a.down_mbps, 0);
  const totalUp = adapters.reduce((s, a) => s + a.up_mbps, 0);
  const totalWeight = adapters.reduce(
    (s, a) => s + (a.state === "no internet" || a.weight <= 0 ? 0 : a.weight),
    0,
  );
  const multiLinkMode = status.active && adapters.length > 1;
  const singleLinkMode = status.active && adapters.length === 1;
  const hasError = !status.active && Boolean(status.last_error);

  const dotColor = hasError
    ? C.statusError
    : status.active
      ? singleLinkMode
        ? C.statusStandby
        : C.statusActive
      : C.statusOff;

  const statusParts: string[] = [];
  if (pendingText) {
    statusParts.push(pendingText);
  } else if (hasError) {
    statusParts.push(t.statusError);
  } else if (status.active) {
    statusParts.push(singleLinkMode ? t.statusSingleLink : t.statusActive);
    if (!singleLinkMode) statusParts.push(t.linksCount(adapters.length));
    if (status.uptime_sec > 0) statusParts.push(formatUptime(status.uptime_sec, t.locale));
  } else {
    statusParts.push(t.statusDisabled);
  }

  return (
    <>
      <PanelSection>
        <PanelSectionRow>
          <ToggleField
            label={t.netMergeLabel}
            description={
              <span style={S.toggleDesc}>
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
              style={S.errorBox}
            >
              <div style={S.errorText}>
                <FaExclamationTriangle size={12} color={C.statusError} style={{ flexShrink: 0 }} />
                <span>{status.last_error}</span>
              </div>
              <span style={{ fontSize: "11px", color: C.textMuted, flexShrink: 0 }}>{t.dismissBtn}</span>
            </Focusable>
          </PanelSectionRow>
        )}

        {multiLinkMode && (
          <PanelSectionRow>
            <div style={S.combinedBar}>
              <span style={{ fontSize: "11px", color: C.textMuted }}>{t.combinedLabel}</span>
              <SpeedValue down={totalDown} up={totalUp} large />
            </div>
          </PanelSectionRow>
        )}
      </PanelSection>

      {status.active && (
        <PanelSection title={t.sectionAdapters}>
          {adapters.length > 0 ? (
            <>
              {adapters.map((adapter, idx) => (
                <PanelSectionRow key={adapter.name || idx}>
                  <AdapterCard adapter={adapter} totalWeight={totalWeight} multiLink={multiLinkMode} t={t} />
                </PanelSectionRow>
              ))}
              {singleLinkMode && (
                <PanelSectionRow>
                  <div style={S.hint}>{t.singleLinkHint}</div>
                </PanelSectionRow>
              )}
            </>
          ) : (
            <PanelSectionRow>
              <div style={{ fontSize: "12px", color: C.textMuted, padding: "4px 0" }}>{t.waitingAdapters}</div>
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
            description={(status.active ? formatIpv6State(status.ipv6_state, t) : null) ?? t.ipv6Desc}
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
            onClick={() => void runExclusive(t.resetting, () => resetRoutes())}
          >
            {t.resetRoutesBtn}
          </ButtonItem>
        </PanelSectionRow>
      </PanelSection>
    </>
  );
}

export default definePlugin(() => ({
  name: "Net-Merge",
  titleView: <div className={staticClasses.Title}>Net-Merge</div>,
  content: <Content />,
  icon: <FaNetworkWired />,
}));
