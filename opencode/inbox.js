// AuraTeam inbox plugin for OpenCode.
//
// It runs `aurateam-inbox-hook --app opencode` and adds what the script prints to the conversation: the session token
// and a fixed line saying how many messages wait. OpenCode's context reaches the model with the user's role, so no
// text another party wrote goes this way; the agent reads the mail with the `peer_inbox` tool. Nothing goes into the
// system prompt or into the text the user typed. It never fails a turn: any error adds nothing.
//
// One file for both plugin APIs: `server` is OpenCode 1.x, `setup` is the 2.x engine of the desktop app.

import { execFile } from "node:child_process"
import { randomBytes } from "node:crypto"
import { homedir } from "node:os"
import { join } from "node:path"

const hookPath = () => process.env.AURATEAM_INBOX_HOOK || join(homedir(), ".local", "bin", "aurateam-inbox-hook")

function runHook(event, sessionID, directory) {
  return new Promise((resolve) => {
    try {
      const child = execFile(
        hookPath(),
        ["--app", "opencode", "--format", "text", "--event", event],
        { cwd: directory, timeout: 20000, maxBuffer: 4 * 1024 * 1024 },
        (error, stdout) => resolve(error ? "" : String(stdout).trim()),
      )
      child.stdin.on("error", () => {})
      child.stdin.end(JSON.stringify({ session_id: sessionID, cwd: directory }))
    } catch {
      resolve("")
    }
  })
}

// One call at a time per session (parallel tool calls would print the same message twice). The first call of a
// session in this process registers it and prints the session token; later calls only print mail not shown yet.
// A subtask (a child session) is part of its parent's work: it gets no session or mail of its own.
function makeInbox(getSession, fallbackDirectory) {
  const started = new Set()
  const queues = new Map()
  const known = new Map()
  const describe = async (sessionID) => {
    if (!known.has(sessionID)) {
      const session = await getSession(sessionID)
      if (!session) return undefined
      known.set(sessionID, {
        subtask: Boolean(session.parentID),
        directory: session.location?.directory || session.directory || fallbackDirectory,
      })
    }
    return known.get(sessionID)
  }
  return (sessionID) => {
    const next = (queues.get(sessionID) || Promise.resolve()).then(async () => {
      if (!sessionID) return ""
      const session = await describe(sessionID)
      if (!session || session.subtask || !session.directory) return ""
      const text = await runHook(started.has(sessionID) ? "check" : "start", sessionID, session.directory)
      if (text) started.add(sessionID)
      return text
    })
    const safe = next.catch(() => "")
    queues.set(sessionID, safe)
    return safe
  }
}

// Part ids must start with "prt" and sort by creation time.
let sequence = 0
function partID() {
  const stamp = (BigInt(Date.now()) * 0x1000n + BigInt(++sequence & 0xfff)) & 0xffffffffffffn
  return "prt_" + stamp.toString(16).padStart(12, "0") + randomBytes(7).toString("hex")
}

// OpenCode 1.x (the CLI)
async function server({ client, directory }) {
  const inbox = makeInbox(async (id) => (await client.session.get({ path: { id } })).data, directory)
  return {
    // A deleted conversation ends its AuraTeam session. (OpenCode reports no "closed": silent sessions leave the
    // list by themselves.)
    event: async ({ event }) => {
      const info = event?.type === "session.deleted" ? event.properties?.info : undefined
      if (info?.id && !info.parentID) await runHook("end", info.id, info.directory || directory)
    },
    // Before a turn: a separate part marked synthetic (hidden context), beside the user's own text part.
    "chat.message": async (input, output) => {
      const text = await inbox(input.sessionID)
      if (!text) return
      output.parts.push({
        id: partID(),
        sessionID: input.sessionID,
        messageID: output.message.id,
        type: "text",
        synthetic: true,
        text,
      })
    },
    // While working: appended to the tool's result.
    "tool.execute.after": async (input, output) => {
      if (typeof output?.output !== "string" && !Array.isArray(output?.content)) return
      const text = await inbox(input.sessionID)
      if (!text) return
      if (typeof output.output === "string") output.output += "\n\n" + text
      else output.content.push({ type: "text", text }) // an MCP tool's raw result
    },
  }
}

// OpenCode 2.x (the engine of the desktop app)
async function setup(ctx) {
  const inbox = makeInbox((sessionID) => ctx.session.get({ sessionID }), ctx.location?.directory)
  // Before a turn: a synthetic message of its own; the user's prompt is not touched.
  await ctx.session.hook("prompt", async (event) => {
    try {
      const text = await inbox(event.sessionID)
      if (!text) return
      await ctx.session.synthetic({
        sessionID: event.sessionID,
        text,
        description: "AuraTeam inbox",
        delivery: "steer",
        resume: false, // never starts a turn of its own
      })
    } catch {
      // the user's prompt goes on without the mail; it is still in the inbox
    }
  })
  // While working: added to the tool's result.
  await ctx.tool.hook("execute.after", async (event) => {
    try {
      // Inside code mode a tool's result goes to a script, not to the model: wait for the outer call.
      if (event.status !== "completed" || event.codemode || !event.result) return
      const result = event.result
      const content =
        typeof result.content === "string" ? [{ type: "text", text: result.content }] : [...(result.content ?? [])]
      if (!content.length && result.output !== undefined) {
        const output = typeof result.output === "string" ? result.output : JSON.stringify(result.output)
        content.push({ type: "text", text: output })
      }
      const text = await inbox(event.sessionID)
      if (!text) return
      content.push({ type: "text", text })
      event.result = { ...result, content }
    } catch {
      // never fail a tool call
    }
  })
}

export default { id: "aurateam-inbox", server, setup }
