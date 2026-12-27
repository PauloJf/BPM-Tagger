import { useAuth } from "../lib/auth";
import { useTitle } from "../hooks/useTitle";
import PageHeader from "../components/PageHeader";
import { Strobe } from "../ui";

/** The player accounts' About page. Written for the person on a run, not the admin:
 *  what Run does and how to drive it. It reads only `version` from /api/me, the one
 *  endpoint players are allowed. */

const HOW: [string, string][] = [
  ["Your pace", "The big number is steps per minute. Drag the ruler, use the buttons beside it, or pick a saved pace."],
  ["Tempo lock", "Songs are sped up or slowed down to land on your pace. Their pitch stays the same. Turn the lock off to hear them at their own speed."],
  ["The dots", "They stand still while the music is on your pace, and drift when it isn't, like the dots on a turntable."],
  ["Half and double time", "An 80 BPM song fits a 160 pace, with a beat on every second step. The queue uses those songs too."],
  ["The queue", "Start run picks songs that fit your pace and keeps adding more, so the music doesn't stop before you do."],
  ["Stars and dislikes", "Starred songs come up first in your next queue. A disliked song is skipped now and never picked again."],
];

const CONTROLS: [string, string][] = [
  ["Play, pause and skip", "On screen, on your lock screen, or with your headphones."],
  ["Move within a song", "Tap or drag on the waveform."],
  ["No connection", "Save a pace for offline before you leave, and it plays without a network."],
  ["On your home screen", "Add BPM Tagger from your browser's menu to open it like an app. It needs a secure (https) address."],
];

const List = ({ title, items }: { title: string; items: [string, string][] }) => (
  <section>
    <h2 className="help-title">{title}</h2>
    <dl className="help-list">
      {items.map(([name, text]) => <div key={name}><dt>{name}</dt><dd>{text}</dd></div>)}
    </dl>
  </section>
);

export default function PlayerAbout() {
  useTitle("About");
  const { version, logout } = useAuth();
  return (
    <>
      <PageHeader title="Running with BPM Tagger" subtitle="Pick a pace, press start, and every song lands on your steps." />
      <Strobe drift={0} playing={false} locked />
      <div className="help-cols">
        <List title="How it works" items={HOW} />
        <List title="Controls" items={CONTROLS} />
      </div>
      <p className="help-foot">
        You are signed in as a player: you can play music, but not change the library or its settings.
        {version ? ` Version ${version}.` : ""}
      </p>
      <button type="button" className="btn btn-soft" onClick={() => logout()}>Sign out</button>
    </>
  );
}
