import { lazy, Suspense, useState, useRef, useEffect } from "react"
import {
  ArrowUp,
  ArrowUpLeft,
  Brain,
  ChevronDown,
  CodeXml,
  File,
  FilePlus2,
  Folder,
  FolderOpen,
  Menu,
  MessageSquare,
  Moon,
  PanelLeft,
  Pencil,
  Plus,
  Search,
  Square,
  Sun,
  Terminal,
  Trash2,
  X,
  Cpu,
  ShieldCheck,
  Sparkles,
} from "lucide-react"

const Answer = lazy(() => import("./Answer"))

type Summary = { id: string; title: string; workspace: number }
type Item = { role: string; content: string; name?: string; label?: string }
type Review = { name: string; label: string; preview: string; token: string }
type Chat = Summary & { messages: Item[]; pending?: Review }
type Health = {
  model: string
  bot_name: string
  ok: boolean
  workspaces: string[]
}
type Panel = "files" | "memory" | "permissions" | null

async function request(path: string, method = "GET", data?: unknown) {
  const result = await fetch("/api/" + path, {
    method,
    headers: { "Content-Type": "application/json", "X-Mini": "1" },
    body: JSON.stringify(data),
  })
  if (!result.ok) {
    const detail = (await result.json().catch(() => ({}))).detail
    throw new Error(
      typeof detail === "string"
        ? detail
        : "Request failed. Check the backend and try again."
    )
  }
  return result
}
async function api(path: string, method = "GET", data?: unknown) {
  return (await request(path, method, data)).json()
}
function Orb() {
  return (
    <svg className="orb" viewBox="0 0 100 100" aria-hidden="true">
      <defs>
        <linearGradient id="mini" x1="0" y1="0" x2=".85" y2="1">
          <stop stopColor="#8be9ff" />
          <stop offset=".52" stopColor="#9981ff" />
          <stop offset="1" stopColor="#edb6ff" />
        </linearGradient>
      </defs>
      {Array.from({ length: 22 }, (_, i) => (
        <ellipse
          key={i}
          cx="50"
          cy="50"
          rx="42"
          ry={19 + i * 0.38}
          transform={"rotate(" + i * 8 + " 50 50)"}
          fill="none"
          stroke="url(#mini)"
          strokeWidth="1.5"
        />
      ))}
    </svg>
  )
}
function Message({ item }: { item: Item }) {
  if (item.role === "action")
    return (
      <details>
        <summary>
          <Terminal />
          {item.name?.replaceAll("_", " ")} <span>{item.label}</span>
          <ChevronDown />
        </summary>
        <pre>{item.content}</pre>
      </details>
    )
  if (item.role === "user") return <div className="user">{item.content}</div>
  return (
    <article>
      <Orb />
      <div>
        <Suspense fallback={item.content}>
          <Answer content={item.content} />
        </Suspense>
      </div>
    </article>
  )
}

const suggestions = [
  {
    icon: FilePlus2,
    title: "Create a file",
    text: "Create a README.md for a new project. Ask me about the project first.",
  },
  {
    icon: CodeXml,
    title: "Explore code",
    text: "Explore this workspace and explain how the code is organized.",
  },
  {
    icon: Terminal,
    title: "Run a command",
    text: "Show me the current working directory using the terminal.",
  },
]
export default function App() {
  const [dark, theme] = useState(localStorage.theme !== "light")
  const [side, toggle] = useState(innerWidth > 760)
  const [panel, show] = useState<Panel>(null)
  const [info, health] = useState<Health>()
  const [chats, list] = useState<Summary[]>([])
  const [chat, select] = useState<Chat>()
  const [index, choose] = useState(0)
  const [query, search] = useState("")
  const [draft, write] = useState("")
  const [prefs, remember] = useState("")
  const [editing, edit] = useState("")
  const [loading, busy] = useState(false)
  const [partial, stream] = useState("")
  const [notice, alertUser] = useState("")
  const [file, view] = useState<{
    path: string
    entries?: string[]
    text?: string
  }>({ path: "." })
  const controller = useRef<AbortController | null>(null)
  const end = useRef<HTMLDivElement>(null)
  const input = useRef<HTMLTextAreaElement>(null)
  const pending = chat?.pending
  const bot = info?.bot_name || "Mini"
  const root = info?.workspaces[index] || "workspace"
  const fail = (error: Error) => alertUser(error.message)
  function active(c?: Chat) {
    select(c)
    if (c) {
      localStorage.chat = c.id
      choose(c.workspace)
    } else delete localStorage.chat
  }
  async function refresh() {
    const data = await api("chats")
    list(data.chats)
    remember(data.preferences)
  }

  useEffect(() => {
    function ping() {
      api("health")
        .then(health)
        .catch(() => health(undefined))
    }
    ping()
    const id = setInterval(ping, 30000)
    let canceled = false
    api("chats")
      .then(async (data) => {
        if (canceled) return
        list(data.chats)
        remember(data.preferences)
        const key = localStorage.chat
        if (data.chats.some((c: Summary) => c.id === key)) {
          const saved = await api("chats/" + key)
          if (!canceled && key === localStorage.chat) active(saved)
        }
      })
      .catch(fail)
    return () => {
      canceled = true
      clearInterval(id)
    }
  }, [])
  useEffect(() => {
    end.current?.scrollIntoView({ block: "end" })
  }, [chat, partial, loading])
  function reset() {
    active()
    alertUser("")
    write("")
    stream("")
    show(null)
    if (innerWidth <= 760) toggle(false)
    input.current?.focus()
  }
  async function browse(path = ".") {
    view({
      ...(await api(
        "files?index=" + index + "&path=" + encodeURIComponent(path)
      )),
      path,
    })
    show("files")
  }
  async function send(approve?: boolean) {
    if (loading || (!pending && !draft.trim())) return
    const abort = new AbortController()
    controller.current = abort
    busy(true)
    alertUser("")
    stream("")
    try {
      const body = {
        id: chat?.id,
        workspace: index,
        text: pending ? "" : draft,
        decision: pending?.token,
        approve,
      }
      const result = await fetch("/api/chat", {
        method: "POST",
        headers: { "X-Mini": "1", "Content-Type": "application/json" },
        body: JSON.stringify(body),
        signal: abort.signal,
      })
      if (!result.ok || !result.body) {
        const detail = (await result.json().catch(() => ({}))).detail
        throw new Error(
          typeof detail === "string"
            ? detail
            : "Could not send. Check the backend and message length."
        )
      }
      write("")
      const reader = result.body
        .pipeThrough(new TextDecoderStream())
        .getReader()
      let buffer = ""
      while (true) {
        const { done, value } = await reader.read()
        if (done) break
        const lines = (buffer + value).split("\n")
        buffer = lines.pop() || ""
        for (const line of lines) {
          const data = JSON.parse(line)
          if (data.chat) {
            active(data.chat)
            stream("")
          }
          if (data.delta) stream((old) => old + data.delta)
          if (data.error) stream("")
          if (data.error || data.warning) alertUser(data.error || data.warning)
        }
      }
    } catch (e) {
      if (abort.signal.aborted) {
        alertUser("Stopped. Completed actions are saved.")
        stream("")
      } else fail(e as Error)
    } finally {
      busy(false)
      controller.current = null
      refresh().catch(fail)
      input.current?.focus()
    }
  }
  async function manage(c: Summary, remove = false) {
    if (remove) {
      if (
        !confirm(
          "Delete this conversation and its history? Workspace files will be kept."
        )
      )
        return
      await api("chats/" + c.id, "DELETE")
      if (chat?.id === c.id) reset()
    } else {
      const text = prompt("Rename chat", c.title)?.trim()
      if (!text) return
      const renamed = await api("chats/" + c.id, "PATCH", { text })
      if (chat?.id === c.id) active(renamed)
    }
    await refresh()
  }
  return (
    <div className={"app " + (dark ? "dark" : "light")}>
      {side && (
        <>
          <div className="shade mobile" onClick={() => toggle(false)} />
          <aside>
            <div className="brand">
              <Orb />
              OpenWeight Cloud
              <button title="Hide sidebar" onClick={() => toggle(false)}>
                <PanelLeft />
              </button>
            </div>
            <button className="new" disabled={loading} onClick={reset}>
              <Plus />
              New chat
            </button>
            <label className="find">
              <Search />
              <input
                placeholder="Search chats"
                value={query}
                onChange={(e) => search(e.target.value)}
              />
            </label>
            <button onClick={() => browse().catch(fail)}>
              <FolderOpen />
              Workspace files
            </button>
            <button
              onClick={() => {
                edit(prefs)
                show("memory")
              }}
            >
              <Brain />
              Memory
            </button>
            <h4>Recent chats</h4>
            <div className="history">
              {chats.length === 0 && <p>Your chats will appear here</p>}
              {chats
                .filter((c) =>
                  c.title.toLowerCase().includes(query.toLowerCase())
                )
                .map((c) => (
                  <div
                    className={"row " + (c.id === chat?.id ? "active" : "")}
                    key={c.id}
                  >
                    <button
                      disabled={loading}
                      onClick={() =>
                        api("chats/" + c.id)
                          .then((data) => {
                            reset()
                            active(data)
                          })
                          .catch(fail)
                      }
                    >
                      <MessageSquare />
                      <span>{c.title}</span>
                    </button>
                    <button
                      disabled={loading}
                      title="Rename"
                      onClick={() => manage(c).catch(fail)}
                    >
                      <Pencil />
                    </button>
                    <button
                      disabled={loading}
                      title="Delete"
                      onClick={() => manage(c, true).catch(fail)}
                    >
                      <Trash2 />
                    </button>
                  </div>
                ))}
            </div>
            <footer>
              <button onClick={() => show("permissions")}>
                <ShieldCheck />
                Permissions
              </button>
              <button
                title="Toggle theme"
                onClick={() => {
                  localStorage.theme = dark ? "light" : "dark"
                  theme(!dark)
                }}
              >
                {dark ? <Sun /> : <Moon />}
              </button>
            </footer>
          </aside>
        </>
      )}
      <main>
        <header>
          {!side && (
            <button title="Show sidebar" onClick={() => toggle(true)}>
              <Menu />
            </button>
          )}
          <div className="model">
            <Cpu />
            <span>{info?.model || "Model unavailable"}</span>
            <i
              className={info?.ok ? "online" : ""}
              title={info?.ok ? "Connected" : "Offline"}
            />
          </div>
          <button
            className="folder"
            title={root}
            onClick={() => browse().catch(fail)}
          >
            <Folder />
            <span>{root.split(/[\\/]/).pop()}</span>
          </button>
        </header>
        <div className={"scroll " + (!chat ? "empty" : "")}>
          {!chat ? (
            <section className="welcome">
              <Orb />
              <h1>
                Hey, I’m <strong>{bot}</strong>
              </h1>
              <p>How can I help you today?</p>
            </section>
          ) : (
            <section className="thread">
              {chat.messages.map((item, i) => (
                <Message item={item} key={i} />
              ))}
              {partial ? (
                <Message item={{ role: "assistant", content: partial }} />
              ) : (
                loading && (
                  <div className="thinking">
                    <Sparkles /> {bot} is working…
                  </div>
                )
              )}
              {pending && !loading && (
                <div className="review">
                  <b>Approve {pending.name.replaceAll("_", " ")}?</b>
                  <p>
                    {pending.name === "run_command"
                      ? "This command runs as the server user and may affect files outside this workspace. Review every part before approving."
                      : pending.label}
                  </p>
                  <small>{root}</small>
                  <pre>{pending.preview}</pre>
                  <button onClick={() => send(false)}>Deny</button>
                  <button className="primary" onClick={() => send(true)}>
                    Approve once
                  </button>
                </div>
              )}
              <div ref={end} />
            </section>
          )}
        </div>
        <section className={"bottom " + (!chat ? "start" : "")}>
          {notice && (
            <div className="notice">
              {notice}
              <button title="Dismiss" onClick={() => alertUser("")}>
                <X />
              </button>
            </div>
          )}
          <div className="composer">
            <textarea
              ref={input}
              value={draft}
              maxLength={8000}
              rows={2}
              placeholder={
                pending
                  ? "Review the action above"
                  : "Ask " + bot + " anything…"
              }
              disabled={!!pending || loading}
              onChange={(e) => write(e.target.value)}
              onKeyDown={(e) => {
                if (
                  e.key === "Enter" &&
                  !e.shiftKey &&
                  !e.nativeEvent.isComposing
                ) {
                  e.preventDefault()
                  send()
                }
              }}
            />
            <div className="bar">
              <label title={root}>
                <FolderOpen />
                <select
                  aria-label="Workspace"
                  disabled={!!chat || loading}
                  value={index}
                  onChange={(e) => choose(+e.target.value)}
                >
                  {(info?.workspaces || ["workspace"]).map((p, i) => (
                    <option key={p} value={i}>
                      {p.split(/[\\/]/).pop()}
                    </option>
                  ))}
                </select>
                {!chat && <ChevronDown />}
              </label>
              <button
                title="Tool permissions"
                onClick={() => show("permissions")}
              >
                <ShieldCheck />
                Ask first
              </button>
              {loading ? (
                <button
                  className="send"
                  title="Stop"
                  onClick={() => controller.current?.abort()}
                >
                  <Square />
                </button>
              ) : (
                <button
                  className="send"
                  title="Send"
                  disabled={!!pending || !draft.trim()}
                  onClick={() => send()}
                >
                  <ArrowUp />
                </button>
              )}
            </div>
          </div>
          {!chat ? (
            <div className="ideas">
              {suggestions.map(({ icon: Icon, title, text }) => (
                <button
                  key={title}
                  onClick={() => {
                    write(text)
                    input.current?.focus()
                  }}
                >
                  <Icon />
                  {title}
                  <ArrowUpLeft />
                </button>
              ))}
            </div>
          ) : (
            <small>
              {bot} can make mistakes. Review changes before approving.
            </small>
          )}
        </section>
      </main>
      {panel && (
        <div className="shade" onClick={() => show(null)}>
          <section
            role="dialog"
            className="panel"
            onClick={(e) => e.stopPropagation()}
          >
            <button className="close" title="Close" onClick={() => show(null)}>
              <X />
            </button>
            {panel === "memory" ? (
              <>
                <h2>Memory</h2>
                <p>
                  What should {bot} remember across chats? These preferences are
                  saved on this server and included in every conversation.
                </p>
                <textarea
                  rows={7}
                  maxLength={1500}
                  value={editing}
                  onChange={(e) => edit(e.target.value)}
                  placeholder="I prefer Python and concise explanations…"
                />
                <button
                  className="primary"
                  disabled={loading}
                  onClick={() =>
                    api("preferences", "PUT", { text: editing })
                      .then(() => {
                        remember(editing)
                        show(null)
                      })
                      .catch(fail)
                  }
                >
                  Save preferences
                </button>
              </>
            ) : panel === "permissions" ? (
              <>
                <h2>Tool permissions</h2>
                <p>
                  Mini can list, search, read and create files in the selected
                  workspace.
                </p>
                <p>
                  Edits, moves, deletions and each terminal command need your
                  approval. Shell commands can access anything available to the
                  server account.
                </p>
                <p>Choose a configured workspace when starting a new chat.</p>
                <pre>{root}</pre>
              </>
            ) : (
              <>
                <h2>Workspace files</h2>
                <small>{root}</small>
                <p>{file.path}</p>
                {file.path !== "." && (
                  <button
                    onClick={() =>
                      browse(
                        file.path.split("/").slice(0, -1).join("/") || "."
                      ).catch(fail)
                    }
                  >
                    ↑ Parent folder
                  </button>
                )}
                {file.entries?.map((entry) => (
                  <button
                    key={entry}
                    onClick={() =>
                      browse(
                        (file.path === "." ? "" : file.path + "/") +
                          entry.replace(/\/$/, "")
                      ).catch((e) => {
                        show(null)
                        fail(e)
                      })
                    }
                  >
                    {entry.endsWith("/") ? <Folder /> : <File />}
                    {entry}
                  </button>
                ))}
                {file.entries?.length === 0 && <p>No files here yet.</p>}
                {file.text !== undefined && <pre>{file.text}</pre>}
              </>
            )}
          </section>
        </div>
      )}
    </div>
  )
}
