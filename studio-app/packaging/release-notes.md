**Which file?** Recap Studio comes in two editions, both free, for Windows and now for Linux. They keep the same projects and settings, and installing one over the other switches between them. Each copy updates to its own edition.

- **Recap Studio Lite**: the whole app, with no plugins. You can add single plugins in Settings → Manage plugins.
  - Windows: `Recap-Studio-Lite-{version}-setup.exe` (installs it) or `Recap-Studio-Lite-{version}-portable.zip`.
  - Linux: `Recap-Studio-Lite-{version}-x86_64.AppImage`.
- **Recap Studio Full Suite**: Lite with [Recap Studio's plugins](https://github.com/shivamshukla13jun/maga-recap-plugins#readme) built in: finding the series, what's trending to make a project of, automation, posting to YouTube, branding, passing a site's Cloudflare check yourself in a window, more languages and file types.
  - Windows: `Recap-Studio-Full-Setup-{version}.exe` or `Recap-Studio-Full-Portable-{version}.zip`.
  - Linux: `Recap-Studio-Full-{version}-x86_64.AppImage`.

Copies on 0.1.x update to Lite. To move to Full Suite, install its setup over Lite once.

**On Linux:** an AppImage runs on Ubuntu 22.04, Debian 12, Fedora 36 or newer (64-bit). Make it executable (`chmod +x`, or Properties → Allow executing), then start it. [Linux](https://github.com/shivamshukla13jun/manga-recap-studio/blob/main/studio-app/docs/linux.md) in the docs covers where files go, fonts, video encoding and Ubuntu 24.04's sandbox.

## What's new

- **Watch the AI.** When an agent writes the script (Claude Code, Antigravity or Grok) or redraws the thumbnail, **Watch the AI** in the job bar, or **AI activity** beside Script, opens a window with the run's chapters down the side. For each chapter it shows what passed between Recap Studio and the agent (each request, each answer taken or sent back and why, agents starting and stopping with their last words), what the agent is doing (Grok's thinking, what it says, the files and tools it uses; Claude Code's words and tool calls; what Antigravity prints) and what it wrote, scene by scene. It keeps up with a run as it goes, and older runs are there to look back at.
- **A job started elsewhere shows at once.** A job started by a plugin or through Recap Studio's MCP tools now shows its bar while it runs, not only once it ends.
- **No more "null" under the scene list.** The script's scene list ended with the word "null" since 0.5.0.
