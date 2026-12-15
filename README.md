**English** · [简体中文](README.zh-CN.md)

# Veeco

[![CI](https://github.com/victor0210/veeco/actions/workflows/ci.yml/badge.svg)](https://github.com/victor0210/veeco/actions/workflows/ci.yml)
[![GitHub Release](https://img.shields.io/github/v/release/victor0210/veeco?display_name=tag)](https://github.com/victor0210/veeco/releases/latest)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

**Veeco is an AI workspace for managing everyday tasks and making progress on larger goals.**

Hand off a quick task or break a goal into steps you can review. Veeco tracks progress and tells you when it’s time to make a decision or check the result.

## Design principles

**Get more done in fewer steps.**

- **Keep it simple.** Describe the work in one sentence instead of filling out a form. Change a requirement without repeating the background or starting over.
- **Clear progress.** Open a task to see what’s running, what’s blocked and where the results are.
- **Use agents only when needed.** Answer simple questions directly. Use one agent when it’s enough. Add others when parallel work saves time or independent review reduces risk.
- **Local first.** Task history and working files stay on your computer by default. You can follow up from your phone.

[Features](#core-features) · [Model routing](#smart-model-routing) · [Page annotations](#browser-and-page-annotations) · [Devices](#phones-and-connected-computers) · [Desktop pets](#desktop-pets-and-live-notifications) · [Teams](#team-planning-and-collaboration)

[Download for macOS or Linux](https://github.com/victor0210/veeco/releases/latest) · [Run from source](#run-from-source) · [Release notes](CHANGELOG.md)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/workbench-en-dark.png">
  <img alt="Veeco chat drafting a bookshop invitation while the task panel tracks 168 of 240 field guide thumbnails." src="docs/assets/workbench-en-light.png" width="100%">
</picture>

<sub>English-language previews with fictional projects and conversations. Some labels were translated for these screenshots. [Light](docs/assets/workbench-en-light.png) · [Dark](docs/assets/workbench-en-dark.png)</sub>

## Core features

| Feature | What you can do |
| --- | --- |
| Desktop and mobile | Start work on macOS, Linux or the web. Check progress, answer questions and review deliveries from the mobile web app (PWA), iOS or Android. |
| Connected devices | Pair two computers in both directions. Switch hosts on one phone and see decisions waiting on other computers. |
| Project assistants | Let the main bot coordinate projects. Give a dedicated bot its own project directory, knowledge sources, preferences and tools. |
| Model routing | Connect local CLIs, local models and cloud APIs. Let Veeco choose a model by task and stage, or choose one yourself. |
| Tasks and goals | Ask follow-ups, steer a running task or queue instructions. Break a larger goal into milestones, dependencies and acceptance checks. |
| Browser and code | Select an element or a region in the built-in browser and annotate the changes you want. Use Git worktrees for code changes and inspect the diff before accepting a delivery. |
| Workflows and automation | Reuse skills and workflows, schedule recurring tasks and connect Feishu, email or webhooks. |
| Team collaboration | Ask colleagues for input, delegate tasks and review results in shared projects. Follow up in Veeco or Feishu. |
| Usage and cost | Compare token usage and cost trends by project or model, where the engine reports usage. |

### Smart model routing

Veeco decides which project a request belongs to separately from which model should handle it. A progress question, a design proposal and a code review can use different models within one project.

- **Chat and intent.** With lightweight routing enabled, supported providers can use a smaller model to answer directly or pass the goal, project and constraints to the task model.
- **Images.** On Antigravity, a lightweight model with vision can read a screenshot directly. If image input is explicitly unsupported, Veeco can fall back to a compatible model with the original image.
- **Planning, execution and review.** Automatic routing considers the type and complexity of work, available engines and your preference for speed or quality. You can also assign models by stage and set a backup executor.

For example, **Hydrogen Low** can interpret a request while **Neon High** remains selected for execution. The lightweight chat setting leaves your task model and reasoning level intact.

## An assistant that knows which project you mean

You’re turning 240 plant photos into thumbnails. While that runs, a bookshop needs an invitation for its weekend reading group.

> **You**　How are the field guide photos coming along?<br>
> **Lumi**　Field Atlas has thumbnails for 168 of 240 photos. The other 72 are still processing.

> **You**　Draft an invite for Pine Books. This weekend’s reading group is about nature in the city.<br>
> **You**　Open with a question and ask everyone to bring a notebook.

- **Find the original task.** Veeco weighs your current request against project details and earlier tasks. You can ask about the photos again after a change of subject.
- **Switch projects in place.** The invitation goes to Pine Books with its own reference material. Field Atlas stays pinned on the right, with its progress and latest heartbeat.
- **Revise one decision.** The follow-up changes the opening and packing list in the same draft. The event theme, other constraints and previous decisions still apply.

## Know what needs your attention

| What you need to know | Where to look |
| --- | --- |
| Is anything waiting on me? | A task can flag a question, a plan awaiting approval, a blocker or a browser login. Open the alert to act on that task. |
| Is the job still running? | Pin the task. For jobs that report progress, the panel shows the latest count and heartbeat. Stale reports and failures are flagged separately. |
| What finished while I was away? | Unread markers highlight new deliveries. Open a task to inspect files or code changes, or follow up from a paired phone. |
| What’s left on a bigger project? | Use `/goal` to propose milestones and success criteria. Approve the plan, then follow subtasks and dependencies as work progresses. |

**You control when work starts.** In automatic mode, a clear request within the authorized scope can start directly. You can also require confirmation for every task. Ambiguous requests and operations that need separate approval pause for input.

### Tracking a multilingual video project from start to finish

> `/goal` Deliver English and Japanese versions of the reading group trailer by Friday. Each needs subtitles and a voice track. Check every book title and speaker’s name.

In Veeco, split the goal into a glossary review, production for each language and a final check of each video. For production, you can use [VMEG’s AI Video Translator](https://www.vmeg.ai/tools/video-translator/) and [AI Dubbing](https://www.vmeg.ai/tools/ai-dubbing/) tools. Record the reviews separately in Veeco so you can see who still needs to check the Japanese version after the English one is approved.

## Browser and page annotations

Point to the element you want to change. On this fictional Pine Books event page, you can request two edits in one message.

![A sample event page with the time and venue boxed together and a separate comment on the sign-up button.](docs/assets/browser-annotate-en.png)

1. **Open a page.** Load a site or a local preview in the built-in browser on the right. Take over the isolated browser to sign in, then hand it back to the agent. To use an existing session, grant access to the relevant page through the [browser extension](extensions/veeco-tab-bridge/).
2. **Mark the changes.** Turn on the annotation tool. Drag a box around the time and venue and enter “Reduce the line spacing.” Click the sign-up button and enter “Use ‘Reserve a seat’.” Hold `Space` to interact with the page and release it to resume annotating.
3. **Send the edits.** Choose **Add to chat** to review the notes in the composer or **Send** to send them immediately. The agent receives numbered comments with element selectors and region bounds. If the project has editable source code, ask the agent to implement the changes, then refresh the preview to check the result.

## Phones and connected computers

Start a job on your desktop, review it on a laptop and answer a question from your phone. The job and files stay on the original computer. Keep that host running and reachable.

<table>
  <tr>
    <td width="34%" align="center"><a href="docs/assets/mobile-board-en.png"><img src="docs/assets/mobile-board-en.png" width="250" alt="Mobile board with a pending decision from another computer, recent deliveries and active work"></a></td>
    <td width="66%" valign="top">
      <strong>One phone, multiple computers</strong><br>
      Tap a pending decision to open it on the right host. Use the mobile web app or build the <a href="ios/VeecoMobile/">iOS</a> or <a href="android/VeecoMobile/">Android</a> client from source.<br><br>
      <img src="docs/assets/mobile-hosts-en.png" width="350" alt="Three paired computers with one decision waiting on the studio laptop"><br><br>
      <strong>Two-way pairing</strong><br>
      In device settings, generate a pairing code for your own devices. Connect from the other computer with reciprocal pairing enabled. Each can view tasks, assign work and approve plans on the other.
    </td>
  </tr>
</table>

To connect a phone, open device settings on the computer and scan the mobile pairing code. Away from home, use Tailscale or a [self-hosted relay](relay/README.md). The relay supports task interactions but excludes live screen and browser streams. See the [connection guide (Chinese)](docs/OPERATIONS.zh-CN.md).

## Desktop pets and live notifications

<img src="static/icons/bot-avatars/closeup-redpanda-motion.webp" width="48" alt="Red panda"> <img src="static/icons/bot-avatars/closeup-sprout-motion.webp" width="48" alt="Sprout"> <img src="static/icons/bot-avatars/closeup-teapot-motion.webp" width="48" alt="Teapot"> <img src="static/icons/bot-avatars/closeup-radio-motion.webp" width="48" alt="Radio">

Give each assistant a familiar face. A blink or a little head tilt makes it easy to recognize who you’re chatting with as you switch projects.

- **Inside Veeco**, the status pill shows active work, pending decisions and new deliveries. Unread counts stay visible after a notification fades.
- **On macOS**, a little pet lives at the top of the screen. Hover for progress or click to open a task. Enable auto-expand in appearance settings for plan approvals, questions, blockers and new deliveries.
- **On supported iPhones**, a Live Activity shows task status in the Dynamic Island. Tap it to return to the task.

<p align="center"><img src="docs/assets/desktop-island-en.png" width="384" alt="Expanded macOS pet showing a pending plan, a new delivery and a running task"></p>

<sub>Mobile and desktop pet previews use fictional tasks and devices.</sub>

## Team planning and collaboration

**Start with a shared goal.** For a reading group, delegate venue confirmation to a colleague. Make the final invitation depend on acceptance of that result. The goal tree shows who owns each step and which tasks are waiting.

**Available today.** A [self-hosted Org Hub](org-hub/README.md) manages members and shared workstreams. Route questions by responsibility and delegate tasks. When a colleague accepts, the work runs on their computer and a redacted delivery summary comes back. Teams using Feishu can follow delegations through interactive cards. Pair colleagues with selected projects only, keeping personal work and host settings private.

**Planned.** A shared timeline for milestones, decisions and deliveries, plus a catalog of team knowledge, skills and workflow templates with a review step before sharing. See the [team design (Chinese)](docs/v0.3.0-团队流程与消息渠道详细设计.md).

## Get started

### Desktop

Choose a package from [GitHub Releases](https://github.com/victor0210/veeco/releases/latest). On macOS, use the `arm64.dmg` for Apple silicon or the `x64.dmg` for Intel. On x86-64 Linux, choose the AppImage or Debian package.

### Run from source

The web workbench uses Python 3.11+ and SQLite. It needs no frontend build or separate database server.

```sh
git clone https://github.com/victor0210/veeco.git
cd veeco
python3 app.py serve
```

Open [the local workbench](http://127.0.0.1:8765). If prompted to pair, run `python3 app.py pair` in a second terminal from the same directory. Open the file it prints and follow the one-time link within 15 minutes.

### Try a first task

1. **Connect an engine.** Choose an installed, signed-in CLI such as Claude Code, Codex, Antigravity or Gemini CLI. You can also configure a model API or a local runtime such as Ollama, LM Studio or oMLX.
2. **Add a project.** Link a folder with a few sample files. Each project can have its own instructions, knowledge sources and model choices.
3. **Give the agent a bounded request.** Try *“Read the notes in this folder. Draft a five-line invitation and flag any missing details. Don’t send it.”* Open the task card to review the draft, then ask for a shorter opening.

**Local storage and model access.** The source checkout stores its database and working files under `.runtime/` by default. Cloud models and connected services receive the data needed for their requests. Use a local model and check enabled integrations when working with sensitive files.

## Explore the project

- [Desktop](desktop/electron/) · [iOS](ios/VeecoMobile/) · [Android](android/VeecoMobile/) · [Browser tab extension](extensions/veeco-tab-bridge/)
- [Pairing, remote access and integrations (Chinese)](docs/OPERATIONS.zh-CN.md) · [Self-hosted relay](relay/README.md) · [Security](SECURITY.md)
- [Backend](workbench/) · [Web UI](static/) · [Product design (Chinese)](产品与技术设计.md) · [Contributing](CONTRIBUTING.md) · [MIT license](LICENSE)

This README describes the development branch. Check [published releases](https://github.com/victor0210/veeco/releases) for the features in a specific installer.

For development, run `bash scripts/setup-dev.sh` once, then `bash scripts/verify.sh --ci` to run the repository checks.
