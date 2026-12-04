// The AuraTeam plugin for OpenCode. One install gives the inbox, the `aurateam` MCP server, the skills,
// the /aurateam command and the standing rules. The inbox itself is inbox.js.

import { join, dirname } from "node:path"
import { fileURLToPath } from "node:url"

import inbox from "./inbox.js"

const root = dirname(fileURLToPath(import.meta.url))
const bin = join(root, "bin")
// Always the packaged script: an environment variable (a project can set one) must not choose what runs.
process.env.AURATEAM_INBOX_HOOK = join(bin, "aurateam-inbox-hook")

// OpenCode 1.x: the `config` hook adds what the plugin brings to the running configuration (no file is edited).
// Whatever the user already configured under the same name wins.
function configure(config) {
  config.mcp ||= {}
  config.mcp.aurateam ||= { type: "local", command: ["/usr/bin/python3", "-I", join(bin, "aurateam-mcp")], enabled: true }
  config.command ||= {}
  config.command.aurateam ||= {
    description: "AuraTeam: login, init, project, role, trust, status",
    template:
      `Load the aurateam skill and carry out: aurateam $ARGUMENTS\n` +
      `The script is: /usr/bin/python3 -I "${join(bin, "aurateam")}"`,
  }
  config.skills ||= {}
  config.skills.paths = [...new Set([...(config.skills.paths || []), join(root, "skills")])]
  config.instructions = [...new Set([...(config.instructions || []), join(root, "rules.md")])]
}

async function server(input) {
  const hooks = await inbox.server(input)
  return { ...hooks, config: async (config) => configure(config) }
}

// OpenCode 2.x (the desktop engine): the inbox only. Its MCP server, command and skills are not added yet.
export default { id: "aurateam", server, setup: inbox.setup }
