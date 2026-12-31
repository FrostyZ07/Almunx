import { useRef, useState } from "react";
import { createPortal } from "react-dom";
import { ResumePanel } from "./ResumePanel";
import "./resume.css";

/** Opens the resume panel. Shown in the composer, left of the message box. */
export function AttachButton({
  conversationId,
  onDone,
}: {
  conversationId: string;
  onDone: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [open, setOpen] = useState(false);

  return (
    <>
      <button
        type="button"
        className="attach-button"
        aria-label="Resume: upload or manage"
        title="Resume"
        onClick={() => {
          setOpen(true);
          dialog.current?.showModal();
        }}
      >
        📎
      </button>
      {/* Outside the composer's form: a form inside a form is not allowed. */}
      {createPortal(
        <dialog
          ref={dialog}
          className="resume-dialog"
          aria-label="Your resume"
          onClose={() => setOpen(false)}
        >
          {open && (
            <ResumePanel
              conversationId={conversationId}
              onDone={onDone}
              onClose={() => dialog.current?.close()}
            />
          )}
        </dialog>,
        document.body,
      )}
    </>
  );
}
