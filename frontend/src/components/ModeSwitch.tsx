import { Segmented } from "../ui";

export type PlayerMode = "run" | "listen";

/** What the Player page hands down to Run or Listen: the switch, drawn inline for
 *  the desktop header (`fill` false) or as a full-width row on a phone (`fill`
 *  true). Absent when the page is mounted without it (the kiosk shell). */
export type ModeSwitchSlot = (fill: boolean) => React.ReactNode;

const MODES = [
  { value: "run", label: "Run", hint: "Lock every track onto your cadence" },
  { value: "listen", label: "Listen", hint: "Your music at native speed, nothing stretched" },
] as const;

/** The Run | Listen switch at the top of the player page. `fill` stretches it
 *  across the row, which is how it sits on a phone; on desktop it hugs the page
 *  title. */
export default function ModeSwitch({ mode, onChange, fill = false }: {
  mode: PlayerMode;
  onChange: (next: PlayerMode) => void;
  fill?: boolean;
}) {
  return <Segmented label="Player mode" kind="tabs" testId="mode-switch" options={MODES} value={mode} onChange={onChange} fill={fill} />;
}
