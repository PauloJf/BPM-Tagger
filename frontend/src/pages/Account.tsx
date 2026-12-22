import ListenBrainzLink from "../components/ListenBrainzLink";
import NavidromeLink from "../components/NavidromeLink";
import AccountPrefs from "../components/AccountPrefs";
import RunJournal from "../components/RunJournal";
import { useTitle } from "../hooks/useTitle";

/** The signed-in account's own preferences and connections. Members have no
 *  Settings page, so this is where they set their run presets, stretch, picking
 *  and levelling (step 11) and link ListenBrainz and Navidrome. */
export default function Account() {
  useTitle("Account");
  return (
    <>
      <div className="section-label" style={{ marginBottom: 10 }}>
        <span>Account</span>
      </div>
      <h1 style={{ fontSize: 26, fontWeight: 700, letterSpacing: "-0.02em", marginBottom: 18 }}>Your account</h1>
      <div style={{ marginBottom: 18 }}><RunJournal hint="your runs, newest first" /></div>
      <div className="settings-card card">
        <div className="settings-card-header">
          <h2>My preferences</h2>
          <p>Your own run presets, stretch, picking and volume levelling. Anything you leave at the default follows the server's setting.</p>
        </div>
        <AccountPrefs />
      </div>
      <div className="settings-card card">
        <div className="settings-card-header">
          <h2>ListenBrainz</h2>
          <p>Send your plays to your own ListenBrainz profile. Every play counted by the built-in player or a Subsonic app is sent as it happens; if ListenBrainz is unreachable it is retried later.</p>
        </div>
        <ListenBrainzLink />
      </div>
      <div className="settings-card card">
        <div className="settings-card-header">
          <h2>Navidrome</h2>
          <p>Link your own Navidrome user: your stars, ratings and play counts sync with it, and your plays are scrobbled there.</p>
        </div>
        <NavidromeLink />
      </div>
    </>
  );
}
