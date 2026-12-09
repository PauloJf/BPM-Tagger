import ListenBrainzLink from "../components/ListenBrainzLink";
import { useTitle } from "../hooks/useTitle";

/** The signed-in account's own connections. Members have no Settings page, so
 *  this is where they link their ListenBrainz profile; per-account preferences
 *  (plan step 11) will join it. */
export default function Account() {
  useTitle("Account");
  return (
    <>
      <div className="section-label" style={{ marginBottom: 10 }}>
        <span>Account</span>
      </div>
      <h1 style={{ fontSize: 26, fontWeight: 700, letterSpacing: "-0.02em", marginBottom: 18 }}>Your account</h1>
      <div className="settings-card card">
        <div className="settings-card-header">
          <h2>ListenBrainz</h2>
          <p>Send your plays to your own ListenBrainz profile. Every play counted by the built-in player or a Subsonic app is sent as it happens; if ListenBrainz is unreachable it is retried later.</p>
        </div>
        <ListenBrainzLink />
      </div>
    </>
  );
}
