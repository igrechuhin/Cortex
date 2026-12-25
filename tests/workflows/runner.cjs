// Execute a published workflow with inert, ordered boundary calls.
const fs = require("node:fs");
const vm = require("node:vm");
const { source, calls, initial } = JSON.parse(fs.readFileSync(0, "utf8"));
const requests = [];
const phases = [];
const faults = [];
const artifacts = new Map(Object.entries(initial));

// AI: Cleanup and hooks catch agent exceptions. Keep fixture faults outside
// the workflow's exception path so a caught error still fails the scenario.
function fault(message) {
  faults.push(message);
  throw new Error(message);
}

function recordEffects(prompt, reply) {
  if (prompt.includes("conditional Commit") && reply.commit_sha &&
      prompt.includes("prepared stage tree " + reply.committed_tree + ".")) {
    artifacts.set("commit", reply.commit_sha + "@" + reply.committed_tree);
  }
  if (prompt.includes("fix.md First Blocker Repair")) {
    for (const file of reply.changed_files ?? []) artifacts.set(file, "repaired");
  }
  if (prompt.startsWith("Run Finalize")) {
    if (prompt.includes("plan(operation='complete'")) {
      artifacts.set("plan", "archived");
      artifacts.delete("roadmap");
    } else if (prompt.includes("Partial/reopened path")) {
      artifacts.set("plan", "pending");
      const gaps = prompt.match(/gaps=(.*?), files_changed=/);
      if (gaps?.[1] !== "[]") artifacts.set("gaps", gaps?.[1] ?? "missing");
    }
    artifacts.set("progress", reply.completion_outcome);
  }
}

async function agent(prompt, options) {
  const index = requests.length;
  const role = options?.agentType ?? null;
  requests.push({ prompt, agent_type: role });
  const call = calls[index];
  if (!call) fault("exhausted replies at call " + index);
  if (call.agent_type !== role || !prompt.includes(call.prompt) ||
      call.phase !== phases.at(-1)) {
    fault("unexpected call " + index + ": " + phases.at(-1) + " / " + role + " / " + prompt);
  }
  if (call.interrupt) throw new Error(call.interrupt);
  if (call.reply == null) fault("missing reply at call " + index);
  recordEffects(prompt, call.reply);
  return call.reply;
}

async function main() {
  const body = source.replace("export const meta", "const meta");
  const context = {
    // AI: Commit checks instanceof Error when a boundary disconnects. Both
    // sides need the same constructor to preserve the original diagnostic.
    Error,
    agent,
    phase: name => phases.push(name),
    log: () => {},
    pipeline: () => fault("unexpected parallel pipeline"),
  };
  let result = null;
  let interrupted = null;
  try {
    result = await vm.runInNewContext("(async () => {" + body + "\n})()", context);
  } catch (error) {
    interrupted = error.message;
  }
  if (calls.length > requests.length) faults.push("unused replies at call " + requests.length);
  process.stdout.write(JSON.stringify({
    requests, phases, result, interrupted, faults, artifacts: Object.fromEntries(artifacts)
  }));
}

main().catch(error => { console.error(error); process.exitCode = 1; });
