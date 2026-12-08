"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import {
  ArrowDownRight, ArrowRight, BookOpen, Check, ChevronDown, CircleHelp, FileText,
  LoaderCircle, Plus, ScanLine, Send, ShieldCheck, Sparkles, Trash2, Upload,
} from "lucide-react";
import { DEMO_ID, DEMO_TITLE, demoQuestions } from "@/lib/demo";
import {
  deleteDocumentById, fetchDocuments, hasDocumentApi, queryDocumentRag,
  uploadPdfDocument, type DocumentItem, type RagQueryResponse,
} from "@/lib/api";

const livePrompts = ["Summarize the key points.", "What requirements are listed?", "What deadlines are mentioned?"];

function message(error: unknown) {
  return error instanceof Error ? error.message : "Something went wrong. Please try again.";
}

export default function Workspace() {
  const fileInput = useRef<HTMLInputElement>(null);
  const questionInput = useRef<HTMLInputElement>(null);
  const answerHeading = useRef<HTMLHeadingElement>(null);
  const [documents, setDocuments] = useState<DocumentItem[]>([]);
  const [selected, setSelected] = useState(DEMO_ID);
  const [question, setQuestion] = useState("");
  const [demoAnswer, setDemoAnswer] = useState<(typeof demoQuestions)[number] | null>(null);
  const [result, setResult] = useState<RagQueryResponse | null>(null);
  const [askedQuestion, setAskedQuestion] = useState("");
  const [busy, setBusy] = useState<"asking" | "uploading" | "deleting" | null>(null);
  const [connection, setConnection] = useState<"loading" | "ready" | "offline">(hasDocumentApi ? "loading" : "offline");
  const [connectionError, setConnectionError] = useState("");
  const [error, setError] = useState("");
  const [dragging, setDragging] = useState(false);

  const isDemo = selected === DEMO_ID;
  const active = documents.find((document) => document.id === selected);
  const answer = isDemo ? demoAnswer?.answer : result?.answer;
  const score = result?.evaluation.faithfulness_score;
  const showingOverview = result?.answer_mode === "overview";
  const showingPassages = showingOverview || result?.answer_mode === "passages";

  useEffect(() => {
    if (!hasDocumentApi) return;
    let active = true;
    fetchDocuments().then(
      (items) => {
        if (!active) return;
        setDocuments(items);
        setConnection("ready");
      },
      (error: unknown) => {
        if (!active) return;
        setConnectionError(message(error));
        setConnection("offline");
      },
    );
    return () => { active = false; };
  }, []);

  useEffect(() => {
    // Preserve the sample link's intent if it was followed before JavaScript loaded.
    if (window.location.hash !== "#question-panel") return;
    const example = demoQuestions[0];
    const timer = window.setTimeout(() => {
      setDemoAnswer(example);
      setAskedQuestion(example.question);
    });
    return () => window.clearTimeout(timer);
  }, []);

  useEffect(() => {
    if (answer) answerHeading.current?.focus({ preventScroll: true });
  }, [answer]);

  function select(id: string) {
    setSelected(id);
    setQuestion("");
    setAskedQuestion("");
    setResult(null);
    setDemoAnswer(null);
    setError("");
  }

  async function reconnect() {
    setConnection("loading");
    setConnectionError("");
    try {
      setDocuments(await fetchDocuments());
      setConnection("ready");
    } catch (error) {
      setConnection("offline");
      setConnectionError(message(error));
    }
  }

  async function upload(file?: File) {
    if (!file || busy || connection !== "ready") return;
    setError("");
    if (!file.name.toLowerCase().endsWith(".pdf")) {
      setError("Choose a PDF file.");
      return;
    }
    if (file.size > 15 * 1024 * 1024) {
      setError("PDFs must be 15 MB or smaller.");
      return;
    }
    setBusy("uploading");
    try {
      const document = await uploadPdfDocument(file);
      setDocuments((items) => [document, ...items]);
      select(document.id);
    } catch (error) {
      setError(message(error));
    } finally {
      setBusy(null);
    }
  }

  async function remove(document: DocumentItem) {
    if (busy || !window.confirm(`Delete “${document.title}” and its indexed text?`)) return;
    setBusy("deleting");
    setError("");
    try {
      await deleteDocumentById(document.id);
      setDocuments((items) => items.filter((item) => item.id !== document.id));
      if (selected === document.id) select(DEMO_ID);
    } catch (error) {
      setError(message(error));
    } finally {
      setBusy(null);
    }
  }

  function showDemo(example: (typeof demoQuestions)[number]) {
    select(DEMO_ID);
    setDemoAnswer(example);
    setAskedQuestion(example.question);
  }

  async function ask(value: string) {
    const trimmed = value.trim();
    if (trimmed.length < 2 || busy || !active) return;
    setError("");
    setResult(null);
    setAskedQuestion(trimmed);
    setQuestion(trimmed);
    setBusy("asking");
    try {
      setResult(await queryDocumentRag(active.id, trimmed));
    } catch (error) {
      setError(message(error));
      questionInput.current?.focus();
    } finally {
      setBusy(null);
    }
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    void ask(question);
  }

  return (
    <div className="site">
      <header className="topbar">
        <div className="frame topbar-inner">
          <a className="brand" href="./" aria-label="VeriRAG home">
            <span className="brand-mark"><ShieldCheck size={21} /></span>
            <span>VeriRAG</span>
          </a>
          <a className="header-link" href="#workspace">Document workspace <ArrowDownRight size={16} /></a>
        </div>
      </header>

      <main className="frame">
        <section className="hero" aria-labelledby="hero-title">
          <div className="hero-copy">
            <div className="eyebrow"><ScanLine size={17} /> Document intelligence</div>
            <h1 id="hero-title">Ask your PDFs.<br /><em>See the evidence.</em></h1>
            <p>Get answers from your documents, see the exact pages behind them, and review how well each claim is supported.</p>
            <a className="hero-link" href="#question-panel" onClick={() => { if (!busy) showDemo(demoQuestions[0]); }}>
              <Sparkles size={16} /> Try a sample question <ArrowRight size={17} />
            </a>
          </div>
          <div className="hero-preview" aria-hidden="true">
            <div className="preview-title"><FileText size={18} /> Source excerpt <span>PAGE 01</span></div>
            <div className="preview-quote">“Full-time employees receive <mark>20 days of paid annual leave</mark> per calendar year.”</div>
            <div className="preview-credit"><Check size={14} /> Northstar Leave Policy</div>
          </div>
        </section>

        <div id="workspace" className="workspace">
          <aside className="panel library" aria-labelledby="library-title">
            <div className="panel-heading">
              <div className="section-icon"><BookOpen size={19} /></div>
              <div><h2 id="library-title">Document library</h2><p>Choose a document to explore.</p></div>
            </div>
            <input ref={fileInput} type="file" accept=".pdf,application/pdf" hidden
              onChange={(event) => {
                const file = event.currentTarget.files?.[0];
                event.currentTarget.value = "";
                void upload(file);
              }} />
            <button type="button" className={`upload-zone ${dragging ? "dragging" : ""}`}
              disabled={Boolean(busy) || connection !== "ready"}
              onClick={() => fileInput.current?.click()}
              onDragOver={(event) => { event.preventDefault(); if (!busy && connection === "ready") setDragging(true); }}
              onDragLeave={() => setDragging(false)}
              onDrop={(event) => {
                event.preventDefault();
                setDragging(false);
                void upload(event.dataTransfer.files[0]);
              }}>
              {busy === "uploading" ? <LoaderCircle className="spin" size={22} /> : <Upload size={22} />}
              <strong>{busy === "uploading" ? "Indexing your PDF…" : "Upload a PDF"}</strong>
              <span>Searchable PDF · Up to 15 MB</span>
            </button>
            <div className="connection" role="status">
              <span className={`status-dot ${connection === "ready" ? "ready" : ""}`} />
              {connection === "ready" ? "Uploads are scoped to this browser."
                : connection === "loading" ? "Connecting to the document service. Startup can take about a minute."
                  : hasDocumentApi ? "Uploads are currently unavailable." : "PDF uploads are disabled on this deployment."}
              {connection === "offline" && hasDocumentApi && <button onClick={reconnect}>Retry</button>}
              {connection === "offline" && connectionError && <span>{connectionError}</span>}
            </div>

            <div className="library-label">Sample document</div>
            <button className="document" type="button" disabled={Boolean(busy)} aria-pressed={isDemo} onClick={() => select(DEMO_ID)}>
              <span className="document-icon"><FileText size={18} /></span>
              <span className="document-label"><strong>{DEMO_TITLE}</strong><small>2 pages · Guided demo</small></span>
              {isDemo && <Check className="selection-check" size={16} />}
            </button>

            <div className="library-label personal-label">Your PDFs <span>{documents.length}</span></div>
            {documents.length === 0 ? <p className="library-empty">Uploaded documents will appear here.</p> : (
              <ul className="document-list">
                {documents.map((document) => (
                  <li className="document-row" key={document.id}>
                    <button className="document" type="button" disabled={Boolean(busy)}
                      aria-pressed={document.id === selected} onClick={() => select(document.id)}>
                      <span className="document-icon"><FileText size={18} /></span>
                      <span className="document-label"><strong>{document.title}</strong><small>
                        {document.page_count} {document.page_count === 1 ? "page" : "pages"}
                        {document.index_mode === "keyword" && " · Keyword search"}
                      </small></span>
                    </button>
                    <button className="delete-button" type="button" disabled={Boolean(busy)}
                      aria-label={`Delete ${document.title}`} onClick={() => remove(document)}><Trash2 size={17} /></button>
                  </li>
                ))}
              </ul>
            )}
          </aside>

          <section id="question-panel" className="panel conversation" aria-labelledby="ask-title">
            <div className="panel-heading conversation-heading">
              <div className="section-icon"><Sparkles size={19} /></div>
              <div><h2 id="ask-title">{active?.index_mode === "keyword" ? "Search this PDF" : "Ask a question"}</h2><p>{isDemo ? DEMO_TITLE : active?.title}</p></div>
              {isDemo && <span className="mode">Sample mode</span>}
            </div>
            <div className="conversation-body">
              {isDemo ? (
                <>
                  <p className="prompt-label">Choose an example to explore the sample policy.</p>
                  <div className="prompts">
                    {demoQuestions.map((example) => (
                      <button type="button" key={example.label} onClick={() => showDemo(example)} aria-pressed={demoAnswer === example}>
                        {example.label}<ArrowRight size={14} />
                      </button>
                    ))}
                  </div>
                </>
              ) : (
                <>
                  <form className="composer" onSubmit={submit}>
                    <label className="sr-only" htmlFor="question">Question about the selected PDF</label>
                    <input id="question" ref={questionInput} value={question} maxLength={1000}
                      onChange={(event) => setQuestion(event.target.value)}
                      placeholder={active?.index_mode === "keyword" ? "Search by keyword or question…" : "Ask about this document…"} />
                    <button type="submit" disabled={question.trim().length < 2 || Boolean(busy)}>
                      <Send size={17} /> {active?.index_mode === "keyword" ? "Search" : "Ask"}
                    </button>
                  </form>
                  {active?.index_mode === "keyword" ? (
                    <>
                      <p className="prompt-label">Search for terms in your PDF or view a cited overview.</p>
                      <div className="prompts">
                        <button type="button" disabled={Boolean(busy)} onClick={() => ask("Summarize this PDF")}>
                          <BookOpen size={14} /> Show document overview
                        </button>
                      </div>
                    </>
                  ) : <div className="prompts">
                    {livePrompts.map((prompt) => <button type="button" disabled={Boolean(busy)} key={prompt}
                      onClick={() => ask(prompt)}><Plus size={14} />{prompt}</button>)}
                  </div>}
                </>
              )}

              {error && <p role="alert" className="error">{error}</p>}
              {busy === "asking" ? (
                <div className="answer-empty" role="status"><LoaderCircle className="spin" size={25} /><strong>Looking for evidence…</strong>
                  <p>{active?.index_mode === "keyword" ? "Finding passages in the PDF." : "Searching the PDF and checking the answer."}</p>
                </div>
              ) : answer ? (
                <div className="response">
                  <div className="question"><CircleHelp size={17} /> {askedQuestion}</div>
                  <h3 ref={answerHeading} tabIndex={-1}>
                    {isDemo ? "Sample answer" : showingOverview ? "Document overview" : showingPassages ? "Matching passages" : "Answer"}
                  </h3>
                  <p className="answer-text">{answer}</p>
                  {demoAnswer?.quote && (
                    <div className="citation"><span>Page {demoAnswer.page}</span><blockquote>“{demoAnswer.quote}”</blockquote></div>
                  )}
                  {isDemo && <p className="response-note">Prepared example from a fictional policy.</p>}
                  {result && (
                    <>
                      {showingPassages ? <p className="response-note">{result.evaluation.verdict}</p> :
                      <section className="audit" aria-label="Answer evaluation">
                        <div><strong>{score == null ? "No claims scored" : `${Math.round(score * 100)}% supported`}</strong>
                          <span>{result.evaluation.supported_claims} of {result.evaluation.total_claims} claims · {(result.metrics.total_ms / 1000).toFixed(1)}s</span>
                        </div>
                        <p>{result.evaluation.verdict}</p>
                        {!result.is_answerable && <p>The retrieved passages did not answer this question.</p>}
                      </section>}
                      {result.citations.length > 0 && <h4 className="evidence-title">Source citations</h4>}
                      {result.citations.map((citation) => (
                        <div className="citation" key={`${citation.page_number}-${citation.chunk_index}-${citation.quote}`}>
                          <span>Page {citation.page_number}</span><blockquote>“{citation.quote}”</blockquote>
                        </div>
                      ))}
                      {!showingOverview && result.retrieved_chunks.length > 0 && (
                        <details className="retrieval">
                          <summary>Retrieved passages ({result.retrieved_chunks.length}) <ChevronDown size={17} /></summary>
                          {result.metrics.model_used !== "none" && <p className="response-note">{result.metrics.model_used}</p>}
                          {result.retrieved_chunks.map((chunk) => (
                            <div className="citation" key={chunk.chunk_id}>
                              <span>Page {chunk.page_number} · RRF {chunk.rrf_score.toFixed(4)}</span>
                              <blockquote>{chunk.content}</blockquote>
                            </div>
                          ))}
                        </details>
                      )}
                    </>
                  )}
                </div>
              ) : (
                <div className="answer-empty">
                  <span className="empty-icon"><ScanLine size={25} /></span>
                  <strong>{isDemo ? "Explore the evidence" : "Ask about this PDF"}</strong>
                  <p>{isDemo ? "Pick a sample question to see an answer and its source excerpt." : "Your answer, source citations, and claim evaluation will appear here."}</p>
                </div>
              )}
            </div>
          </section>
        </div>
      </main>
      <footer className="frame footer"><span>VeriRAG</span><a href="https://github.com/Karanaldo-07/evaluated-rag-assistant">Source on GitHub <ArrowRight size={14} /></a></footer>
    </div>
  );
}
