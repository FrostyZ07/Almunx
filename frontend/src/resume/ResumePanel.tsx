import { useEffect, useRef, useState, type FormEvent } from "react";
import { ApiError } from "../api";
import {
  deleteResume,
  getResume,
  processResume,
  savePreferences,
  type Preferences,
  type Profile,
  type ResumeState,
} from "./resumeApi";

const MAX_BYTES = 5 * 1024 * 1024;
const ACCEPT =
  ".pdf,.docx,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document";

interface Props {
  conversationId: string;
  onDone: () => void;
  onClose: () => void;
}

export function ResumePanel({ conversationId, onDone, onClose }: Props) {
  const [state, setState] = useState<ResumeState>();
  const [busy, setBusy] = useState<string>();
  const [error, setError] = useState<string>();
  const [replacing, setReplacing] = useState(false);
  const [justRead, setJustRead] = useState(false);

  async function run(label: string, work: () => Promise<ResumeState>) {
    setBusy(label);
    setError(undefined);
    try {
      setState(await work());
      return true;
    } catch (problem) {
      setError(problem instanceof ApiError ? problem.message : "Something went wrong.");
      return false;
    } finally {
      setBusy(undefined);
    }
  }

  useEffect(() => {
    void run("Loading…", getResume);
  }, []);

  async function read(file?: File) {
    if (file && file.size > MAX_BYTES) {
      setError("That file is over 5 MB. Please upload a smaller one.");
      return;
    }
    const id = crypto.randomUUID();
    if (await run("Reading the resume…", () => processResume(conversationId, id, file))) {
      setReplacing(false);
      setJustRead(true);
      onDone();
    }
  }

  const showUpload = state && (!state.profile || replacing);

  return (
    <div className="resume-panel">
      <header>
        <h2>{justRead ? "What are you looking for?" : "Your resume"}</h2>
        <button type="button" className="link" onClick={onClose}>
          Close
        </button>
      </header>
      <p role="status">{busy}</p>
      {error && (
        <p className="resume-error" role="alert">
          {error}{" "}
          {!state && (
            <button type="button" className="link" onClick={() => void run("Loading…", getResume)}>
              Try again
            </button>
          )}
        </p>
      )}
      {showUpload && <Upload freeTier={state.free_tier} busy={!!busy} onPick={read} />}
      {state?.profile && !replacing && (
        <>
          <PreferencesForm
            key={String(justRead)}
            saved={state.preferences}
            busy={!!busy}
            canSkip={justRead}
            onSkip={onClose}
            onSave={async (preferences) => {
              if (await run("Saving…", () => savePreferences(preferences))) onClose();
            }}
          />
          <ProfileView profile={state.profile} />
          <DeleteOrReplace
            busy={!!busy}
            onReplace={() => {
              setReplacing(true);
              setJustRead(false);
            }}
            onDelete={async () => {
              if (await run("Deleting…", deleteResume)) setJustRead(false);
            }}
          />
        </>
      )}
    </div>
  );
}

function Upload({
  freeTier,
  busy,
  onPick,
}: {
  freeTier: boolean;
  busy: boolean;
  onPick: (file?: File) => void;
}) {
  const input = useRef<HTMLInputElement>(null);
  return (
    <section>
      {freeTier && (
        <p className="resume-notice">
          <strong>Please use a made-up resume.</strong> This demo runs on Google's free Gemini tier,
          and Google may use what is sent to improve its products.
        </p>
      )}
      <p>
        We remove email addresses, phone numbers and links before the text goes to Gemini. Your name
        may still be sent. We keep a short profile, not the file, and you can delete it at any time.
      </p>
      <div className="resume-actions">
        <button
          type="button"
          className="primary"
          disabled={busy}
          onClick={() => input.current?.click()}
        >
          Choose a file
        </button>
        <button type="button" disabled={busy} onClick={() => onPick()}>
          Use a sample resume
        </button>
      </div>
      <p className="hint">PDF or Word (.docx), up to 5 MB</p>
      <input
        ref={input}
        type="file"
        accept={ACCEPT}
        hidden
        onChange={(event) => {
          const file = event.target.files?.[0];
          event.target.value = ""; // so the same file can be chosen again
          if (file) onPick(file);
        }}
      />
    </section>
  );
}

function PreferencesForm({
  saved,
  busy,
  canSkip,
  onSave,
  onSkip,
}: {
  saved: Preferences | null;
  busy: boolean;
  canSkip: boolean;
  onSave: (preferences: Preferences) => void;
  onSkip: () => void;
}) {
  const [role, setRole] = useState(saved?.role ?? "");
  const [location, setLocation] = useState(saved?.location ?? "");
  const [remote, setRemote] = useState(saved?.remote ?? "any");

  function submit(event: FormEvent) {
    event.preventDefault();
    event.stopPropagation(); // React would also submit the composer, sending a half-typed message
    onSave({ role: role.trim() || null, location: location.trim() || null, remote });
  }

  return (
    <form className="preferences" onSubmit={submit}>
      <p>A resume shows your past. Tell us what you want next. Leave anything blank.</p>
      <label>
        Role
        <input
          value={role}
          maxLength={80}
          placeholder="For example, AI Engineer"
          onChange={(event) => setRole(event.target.value)}
        />
      </label>
      <label>
        Location
        <input
          value={location}
          maxLength={80}
          placeholder="For example, Hyderabad"
          onChange={(event) => setLocation(event.target.value)}
        />
      </label>
      <label>
        Remote work
        <select
          value={remote}
          onChange={(event) => setRemote(event.target.value as NonNullable<Preferences["remote"]>)}
        >
          <option value="any">Remote or office</option>
          <option value="yes">Only remote</option>
          <option value="no">Only office</option>
        </select>
      </label>
      <div className="resume-actions">
        <button type="submit" className="primary" disabled={busy}>
          Save
        </button>
        {canSkip && (
          <button type="button" onClick={onSkip}>
            Skip
          </button>
        )}
      </div>
    </form>
  );
}

const years = (count: number) => `${count} ${count === 1 ? "year" : "years"}`;

function ProfileView({ profile }: { profile: Profile }) {
  return (
    <details className="profile">
      <summary>
        What we saved: {profile.headline}, {years(profile.years_experience)}
      </summary>
      <h3>Skills</h3>
      <p>{profile.skills.join(", ") || "None found"}</p>
      <h3>Experience</h3>
      <ul>
        {profile.roles.map((role, index) => (
          <li key={index}>
            <strong>{role.title}</strong>, {years(role.years)}. {role.summary}
          </li>
        ))}
      </ul>
      <h3>Education</h3>
      <ul>
        {profile.education.map((item, index) => (
          <li key={index}>{[item.degree, item.field].filter(Boolean).join(", ")}</li>
        ))}
      </ul>
    </details>
  );
}

function DeleteOrReplace({
  busy,
  onReplace,
  onDelete,
}: {
  busy: boolean;
  onReplace: () => void;
  onDelete: () => void;
}) {
  const [confirming, setConfirming] = useState(false);
  if (confirming) {
    return (
      <div className="resume-actions" role="alert">
        <span>
          Delete your profile and preferences? Replies already in your chats stay there.
        </span>
        <button type="button" className="danger" disabled={busy} onClick={onDelete}>
          Delete
        </button>
        <button type="button" onClick={() => setConfirming(false)}>
          Cancel
        </button>
      </div>
    );
  }
  return (
    <div className="resume-actions">
      <button type="button" disabled={busy} onClick={onReplace}>
        Use another resume
      </button>
      <button type="button" className="danger" disabled={busy} onClick={() => setConfirming(true)}>
        Delete my profile
      </button>
    </div>
  );
}
