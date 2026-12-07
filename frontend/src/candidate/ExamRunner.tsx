import { useCallback, useEffect, useId, useMemo, useState, useSyncExternalStore } from "react";
import {
  CheckboxButton,
  CheckboxField,
  CheckboxGroup,
  RadioButton,
  RadioField,
  RadioGroup,
} from "react-aria-components";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";

import { LanguageToggle } from "../app/LanguageToggle";
import { ApiError } from "../shared/api";
import { useNow } from "../shared/hooks";
import { RichText } from "../shared/richtext/RichText";
import { OPTION_KEYS, type Bundle, type BundleQuestion, type OptionKey } from "../shared/types";
import { Button, Modal } from "../shared/ui";
import { db, type LocalAnswer, type LocalSession } from "./db";
import { forgetSession, startSession } from "./session";
import { serverNow, SessionSync, type ClockUpdate, type SyncSnapshot } from "./sync";

interface FlatQuestion extends BundleQuestion {
  sectionTitle: string;
  marksCorrect: string;
  marksWrong: string;
}

function formatRemaining(ms: number): string {
  const total = Math.max(0, Math.ceil(ms / 1000));
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  const mm = String(m).padStart(2, "0");
  const ss = String(s).padStart(2, "0");
  return h > 0 ? `${String(h)}:${mm}:${ss}` : `${mm}:${ss}`;
}

const SYNC_TONE: Record<SyncSnapshot["state"], string> = {
  synced: "bg-green-100 text-green-900",
  pending: "bg-slate-100 text-slate-800",
  offline: "bg-amber-100 text-amber-900",
  signedOut: "bg-red-100 text-red-900",
  failed: "bg-red-100 text-red-900",
};

function SyncBadge({ snapshot }: { snapshot: SyncSnapshot }) {
  const { t } = useTranslation();
  return (
    <span
      role="status"
      data-testid="sync-status"
      data-state={snapshot.state}
      data-pending={snapshot.pending}
      data-stored={snapshot.stored}
      className={`rounded px-2 py-1 text-xs font-medium ${SYNC_TONE[snapshot.state]}`}
    >
      {t(`exam.sync.${snapshot.state}`, { count: snapshot.pending })}
    </span>
  );
}

function OptionBody({ index, children }: { index: number; children: React.ReactNode }) {
  return (
    <>
      <span
        aria-hidden
        className="flex size-7 shrink-0 items-center justify-center rounded-full border border-slate-400 text-sm font-semibold group-data-[selected]:border-blue-900 group-data-[selected]:bg-blue-900 group-data-[selected]:text-white"
      >
        {OPTION_KEYS[index]}
      </span>
      <span className="sr-only">{OPTION_KEYS[index]}.</span>
      <div className="min-w-0 flex-1">{children}</div>
    </>
  );
}

const optionClass =
  "group flex cursor-pointer items-start gap-3 rounded-md border border-slate-300 bg-white p-3 outline-none data-[hovered]:bg-slate-50 data-[selected]:border-blue-900 data-[selected]:bg-blue-50 data-[focus-visible]:ring-2 data-[focus-visible]:ring-blue-500 data-[disabled]:cursor-not-allowed data-[disabled]:opacity-70";

function QuestionPanel({
  question,
  total,
  selected,
  locked,
  resolveImage,
  onChoose,
}: {
  question: FlatQuestion;
  total: number;
  selected: OptionKey[];
  locked: boolean;
  resolveImage: (id: string) => string | undefined;
  onChoose: (selected: OptionKey[]) => void;
}) {
  const { t } = useTranslation();
  const headingId = useId();
  const options = question.options.map((option, index) => (
    <OptionBody key={option.key} index={index}>
      <RichText doc={option.body} resolveImage={resolveImage} />
    </OptionBody>
  ));
  return (
    <article lang={question.locale} className="flex flex-col gap-4">
      <div className="flex flex-wrap items-baseline justify-between gap-2 text-sm text-slate-600">
        <span>{question.sectionTitle}</span>
        <span>
          {t("exam.marking", { correct: question.marksCorrect, wrong: question.marksWrong })}
        </span>
      </div>
      <h2 id={headingId} className="text-lg font-semibold">
        {t("exam.questionOf", { number: question.number, total })}
        <span className="ms-2 text-sm font-normal text-slate-600">
          {question.type === "multiple" ? t("exam.chooseAll") : t("exam.chooseOne")}
        </span>
      </h2>
      <RichText
        doc={question.body}
        resolveImage={resolveImage}
        className="text-base leading-relaxed"
      />
      {question.type === "single" ? (
        <RadioGroup
          aria-labelledby={headingId}
          value={selected[0] ?? null}
          isDisabled={locked}
          onChange={(value) => {
            onChoose([value as OptionKey]);
          }}
          className="flex flex-col gap-2"
        >
          {question.options.map((option, index) => (
            <RadioField key={option.key} value={option.key}>
              <RadioButton className={optionClass}>{options[index]}</RadioButton>
            </RadioField>
          ))}
        </RadioGroup>
      ) : (
        <CheckboxGroup
          aria-labelledby={headingId}
          value={selected}
          isDisabled={locked}
          onChange={(value) => {
            onChoose(value as OptionKey[]);
          }}
          className="flex flex-col gap-2"
        >
          {question.options.map((option, index) => (
            <CheckboxField key={option.key} value={option.key}>
              <CheckboxButton className={optionClass}>{options[index]}</CheckboxButton>
            </CheckboxField>
          ))}
        </CheckboxGroup>
      )}
    </article>
  );
}

function SubmittedView({
  session,
  timeUp,
  snapshot,
  confirmed,
}: {
  session: LocalSession;
  timeUp: boolean;
  snapshot: SyncSnapshot;
  confirmed: boolean;
}) {
  const { t } = useTranslation();
  const done = confirmed && snapshot.pending === 0;
  return (
    <div className="mx-auto mt-10 flex max-w-xl flex-col gap-4 rounded-lg border border-slate-200 bg-white p-6 shadow-sm">
      <h1 className="text-2xl font-semibold">
        {timeUp ? t("exam.timeUpTitle") : t("exam.submittedTitle")}
      </h1>
      {done ? (
        <p
          role="status"
          data-testid="submit-state"
          data-state="done"
          className="rounded-md bg-green-50 p-3 text-green-900"
        >
          {t("exam.allSaved")}
        </p>
      ) : (
        <p
          role="status"
          data-testid="submit-state"
          data-state="pending"
          className="rounded-md bg-amber-50 p-3 text-amber-900"
        >
          {t("exam.pendingSync", { count: snapshot.pending + (confirmed ? 0 : 1) })}
        </p>
      )}
      {snapshot.state === "signedOut" && (
        <Link
          to="/login"
          state={{ from: `/exam/${session.examId}` }}
          className="text-blue-900 underline"
        >
          {t("exam.signInToSync")}
        </Link>
      )}
      <div className="flex flex-wrap gap-3">
        {done && session.rules.show_results && (
          <Link
            to={`/results/${session.examId}`}
            className="rounded-md bg-blue-900 px-4 py-2 font-medium text-white"
          >
            {t("exam.viewResult")}
          </Link>
        )}
        <Link to="/" className="rounded-md border border-slate-300 px-4 py-2">
          {t("exam.backToExams")}
        </Link>
      </div>
    </div>
  );
}

/** The exam itself. Works offline once started: everything it needs is on the device. */
export function ExamRunner({
  initialSession,
  bundle,
  initialAnswers,
  resumed,
}: {
  initialSession: LocalSession;
  bundle: Bundle;
  initialAnswers: LocalAnswer[];
  /** Opened from this device's storage (not just started), so the server's view may be newer. */
  resumed: boolean;
}) {
  const { t } = useTranslation();
  const sessionId = initialSession.sessionId;
  const questions = useMemo<FlatQuestion[]>(
    () =>
      bundle.sections.flatMap((s) =>
        s.questions.map((q) => ({
          ...q,
          sectionTitle: s.title,
          marksCorrect: s.marks_correct,
          marksWrong: s.marks_wrong,
        })),
      ),
    [bundle],
  );
  const [answers, setAnswers] = useState(
    () => new Map(initialAnswers.map((a) => [a.questionId, a.selected])),
  );
  const [clock, setClock] = useState<ClockUpdate>({
    status: initialSession.status,
    deadline: initialSession.deadline,
    skewMs: initialSession.skewMs,
    submitConfirmed: initialSession.submitConfirmed,
  });
  const [submitRequested, setSubmitRequested] = useState(initialSession.submitRequestedAt !== null);
  const [index, setIndex] = useState(() =>
    Math.min(initialSession.currentIndex, Math.max(questions.length - 1, 0)),
  );
  const [autoSubmitted, setAutoSubmitted] = useState(false);
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [saveError, setSaveError] = useState(false);
  const [otherDevice, setOtherDevice] = useState(false);

  const engine = useMemo(() => new SessionSync(sessionId, setClock), [sessionId]);
  useEffect(() => {
    engine.start();
    return () => {
      engine.stop();
    };
  }, [engine]);
  const snapshot = useSyncExternalStore(engine.subscribe, engine.getSnapshot);

  // Refresh the server's view (deadline, status) when a stored session reopens online.
  useEffect(() => {
    if (!resumed || !navigator.onLine) return;
    startSession(initialSession.examId, initialSession.userId).then(
      (s) => {
        setClock({
          status: s.status,
          deadline: s.deadline,
          skewMs: s.skewMs,
          submitConfirmed: s.submitConfirmed,
        });
      },
      (error: unknown) => {
        if (error instanceof ApiError && error.code === "already_submitted") {
          void db.sessions.update(sessionId, { status: "submitted", submitConfirmed: true });
          setClock((c) => ({ ...c, status: "submitted", submitConfirmed: true }));
        } else if (error instanceof ApiError && error.code === "device_approval_required") {
          setOtherDevice(true);
        }
        // Anything else is not fatal: the deadline held here is the server's, and sync
        // keeps it current.
      },
    );
  }, [resumed, initialSession.examId, initialSession.userId, sessionId]);

  const now = useNow(1000);
  const remaining = clock.deadline - (now + clock.skewMs);
  const timeUp = remaining <= 0 || clock.status === "submitted";
  const finished = submitRequested || clock.status === "submitted";

  // The server owns the deadline; when it passes, submit with the deadline as the time.
  useEffect(() => {
    if (submitRequested || clock.status !== "active") return;
    const id = setTimeout(
      () => {
        setSubmitRequested(true);
        setAutoSubmitted(true);
        void engine.submit(clock.deadline);
      },
      Math.max(0, clock.deadline - serverNow(clock.skewMs)),
    );
    return () => {
      clearTimeout(id);
    };
  }, [submitRequested, clock.status, clock.deadline, clock.skewMs, engine]);

  // Screen readers hear the time once at five minutes and once at one minute.
  const announcement =
    remaining > 0 && remaining <= 60_000
      ? t("exam.minutesLeft", { count: 1 })
      : remaining > 0 && remaining <= 5 * 60_000
        ? t("exam.minutesLeft", { count: 5 })
        : "";

  // Integrity log (when the exam turns it on; the engine checks the rule).
  useEffect(() => {
    if (finished) return;
    const onVisibility = () => {
      void engine.recordEvent(document.hidden ? "visibility_hidden" : "visibility_visible");
    };
    const onBlur = () => {
      void engine.recordEvent("window_blur");
    };
    const onFullscreen = () => {
      if (!document.fullscreenElement) void engine.recordEvent("fullscreen_exit");
    };
    document.addEventListener("visibilitychange", onVisibility);
    window.addEventListener("blur", onBlur);
    document.addEventListener("fullscreenchange", onFullscreen);
    return () => {
      document.removeEventListener("visibilitychange", onVisibility);
      window.removeEventListener("blur", onBlur);
      document.removeEventListener("fullscreenchange", onFullscreen);
    };
  }, [engine, finished]);

  // Once the server has the submission and every answer, nothing needs to stay here.
  useEffect(() => {
    if (
      finished &&
      clock.submitConfirmed &&
      snapshot.state === "synced" &&
      snapshot.pending === 0
    ) {
      engine.stop();
      void forgetSession(sessionId);
    }
  }, [finished, clock.submitConfirmed, snapshot.state, snapshot.pending, engine, sessionId]);

  const goTo = useCallback(
    (i: number) => {
      setIndex(i);
      void db.sessions.update(sessionId, { currentIndex: i });
      document.getElementById("question-top")?.focus();
    },
    [sessionId],
  );

  const choose = (questionId: string, selected: OptionKey[]) => {
    if (timeUp || finished) return;
    setAnswers((prev) => new Map(prev).set(questionId, selected));
    engine.recordAnswer(questionId, selected).then(
      () => {
        setSaveError(false);
      },
      () => {
        setSaveError(true);
      },
    );
  };

  if (finished) {
    return (
      <SubmittedView
        session={initialSession}
        timeUp={autoSubmitted || !submitRequested}
        snapshot={snapshot}
        confirmed={clock.submitConfirmed}
      />
    );
  }

  const question = questions[index];
  const answeredCount = questions.filter((q) => (answers.get(q.id)?.length ?? 0) > 0).length;
  const resolveImage = (id: string) => bundle.media[id];
  const lowTime = remaining <= 5 * 60_000;

  return (
    <div
      className="flex min-h-dvh flex-col bg-slate-50 select-none"
      onCopy={(e) => {
        e.preventDefault();
      }}
      onCut={(e) => {
        e.preventDefault();
      }}
      onPaste={(e) => {
        e.preventDefault();
      }}
      onContextMenu={(e) => {
        e.preventDefault();
      }}
    >
      <header className="sticky top-0 z-10 flex flex-wrap items-center gap-3 border-b border-slate-200 bg-white px-4 py-2">
        <span className="min-w-0 flex-1 truncate font-semibold">{bundle.title}</span>
        <SyncBadge snapshot={snapshot} />
        <LanguageToggle />
        <span
          data-testid="timer"
          aria-label={t("exam.timeLeft", { time: formatRemaining(remaining) })}
          className={`rounded px-2 py-1 font-mono text-lg tabular-nums ${lowTime ? "bg-red-100 text-red-900" : "bg-slate-100"}`}
        >
          {formatRemaining(remaining)}
        </span>
        <Button
          variant="primary"
          onPress={() => {
            setConfirmOpen(true);
          }}
        >
          {t("exam.submit")}
        </Button>
        <span aria-live="assertive" className="sr-only">
          {announcement}
        </span>
      </header>

      {(saveError || otherDevice || snapshot.state === "signedOut") && (
        <div
          role="alert"
          className="border-b border-red-200 bg-red-50 px-4 py-2 text-sm text-red-900"
        >
          {saveError && <p>{t("exam.localSaveFailed")}</p>}
          {otherDevice && <p>{t("exam.otherDevice")}</p>}
          {snapshot.state === "signedOut" && (
            <p>
              {t("exam.signedOutWhileSitting")}{" "}
              <Link
                to="/login"
                state={{ from: `/exam/${initialSession.examId}` }}
                className="underline"
              >
                {t("exam.signInAgain")}
              </Link>
            </p>
          )}
        </div>
      )}

      <div className="flex flex-1 flex-col md:flex-row">
        <nav
          aria-label={t("exam.questionNav")}
          className="border-b border-slate-200 bg-white p-3 md:w-64 md:border-e md:border-b-0"
        >
          <p className="mb-2 text-sm text-slate-600">
            {t("exam.answeredCount", { answered: answeredCount, total: questions.length })}
          </p>
          {bundle.sections.map((section) => (
            <div key={section.id} className="mb-3">
              <p className="mb-1 text-xs font-semibold tracking-wide text-slate-600 uppercase">
                {section.title}
              </p>
              <ol className="grid grid-cols-8 gap-1 md:grid-cols-5">
                {section.questions.map((q) => {
                  const i = questions.findIndex((x) => x.id === q.id);
                  const answered = (answers.get(q.id)?.length ?? 0) > 0;
                  return (
                    <li key={q.id}>
                      <Button
                        size="sm"
                        {...(i === index ? { "aria-current": "step" as const } : {})}
                        aria-label={t(answered ? "exam.navAnswered" : "exam.navUnanswered", {
                          number: q.number,
                        })}
                        className={`w-full ${answered ? "bg-blue-900! text-white!" : ""} ${i === index ? "ring-2 ring-amber-500" : ""}`}
                        onPress={() => {
                          goTo(i);
                        }}
                      >
                        {q.number}
                      </Button>
                    </li>
                  );
                })}
              </ol>
            </div>
          ))}
        </nav>

        <main className="flex-1 p-4 md:p-6">
          <div id="question-top" tabIndex={-1} className="mx-auto max-w-3xl outline-none">
            {question && (
              <QuestionPanel
                key={question.id}
                question={question}
                total={questions.length}
                selected={answers.get(question.id) ?? []}
                locked={timeUp}
                resolveImage={resolveImage}
                onChoose={(selected) => {
                  choose(question.id, selected);
                }}
              />
            )}
            <div className="mt-6 flex flex-wrap items-center justify-between gap-2">
              <Button
                isDisabled={index === 0}
                onPress={() => {
                  goTo(index - 1);
                }}
              >
                {t("exam.previous")}
              </Button>
              {question && (answers.get(question.id)?.length ?? 0) > 0 && (
                <Button
                  variant="ghost"
                  onPress={() => {
                    choose(question.id, []);
                  }}
                >
                  {t("exam.clear")}
                </Button>
              )}
              <Button
                variant={index === questions.length - 1 ? "secondary" : "primary"}
                isDisabled={index >= questions.length - 1}
                onPress={() => {
                  goTo(index + 1);
                }}
              >
                {t("exam.next")}
              </Button>
            </div>
          </div>
        </main>
      </div>

      <Modal isOpen={confirmOpen} onOpenChange={setConfirmOpen} title={t("exam.confirmTitle")}>
        <p>{t("exam.confirmBody", { answered: answeredCount, total: questions.length })}</p>
        <div className="flex justify-end gap-2">
          <Button
            onPress={() => {
              setConfirmOpen(false);
            }}
          >
            {t("exam.keepWorking")}
          </Button>
          <Button
            variant="primary"
            onPress={() => {
              setConfirmOpen(false);
              setSubmitRequested(true);
              void engine.submit();
            }}
          >
            {t("exam.confirmSubmit")}
          </Button>
        </div>
      </Modal>
    </div>
  );
}
