# Changelog

## [0.13.0](https://github.com/chocs-cat/tack/compare/v0.12.0...v0.13.0) (2026-12-30)


### Features

* check a project's GEMINI.md and Antigravity's hooks ([#209](https://github.com/chocs-cat/tack/issues/209)) ([266546d](https://github.com/chocs-cat/tack/commit/266546d1018cfc68ade62ee3b1a94e6a5126c640))
* deploy plugins to Antigravity ([#203](https://github.com/chocs-cat/tack/issues/203)) ([9d33264](https://github.com/chocs-cat/tack/commit/9d332644c86a75208a84cd5a831e6fddecae3e18))
* deploy skills to Antigravity, and show it beside the other agents ([#195](https://github.com/chocs-cat/tack/issues/195)) ([e3b87b4](https://github.com/chocs-cat/tack/commit/e3b87b4161174b13ff9191bcd5769986c7462e81)), refs [#192](https://github.com/chocs-cat/tack/issues/192) [#193](https://github.com/chocs-cat/tack/issues/193)
* deploy to the agents that are installed ([#189](https://github.com/chocs-cat/tack/issues/189)) ([46d5745](https://github.com/chocs-cat/tack/commit/46d5745868ac772a2d72463b190c55d7b0367b79)), refs [#132](https://github.com/chocs-cat/tack/issues/132)

## [0.12.0](https://github.com/chocs-cat/tack/compare/v0.11.0...v0.12.0) (2026-12-28)


### Features

* **tui:** remember the picked theme ([#183](https://github.com/chocs-cat/tack/issues/183)) ([f2ca289](https://github.com/chocs-cat/tack/commit/f2ca28967c5be6fef48f6126ed52311d62074a2e)), refs [#178](https://github.com/chocs-cat/tack/issues/178)

## [0.11.0](https://github.com/chocs-cat/tack/compare/v0.10.2...v0.11.0) (2026-12-27)


### Features

* **tui:** use the look shared with corral, with a light theme and state glyphs ([#181](https://github.com/chocs-cat/tack/issues/181)) ([4e71eb1](https://github.com/chocs-cat/tack/commit/4e71eb10452d488a51448fedda4896824759695d)), refs [#172](https://github.com/chocs-cat/tack/issues/172)

## [0.10.2](https://github.com/chocs-cat/tack/compare/v0.10.1...v0.10.2) (2026-12-26)


### Bug Fixes

* upgrade tack through catkit-py, with commands that work in fish ([#176](https://github.com/chocs-cat/tack/issues/176)) ([e2c1fc2](https://github.com/chocs-cat/tack/commit/e2c1fc280e8356d067e5f50b9a8c545977fb9d86)), refs [#168](https://github.com/chocs-cat/tack/issues/168)

## [0.10.1](https://github.com/chocs-cat/tack/compare/v0.10.0...v0.10.1) (2026-12-26)


### Bug Fixes

* don't wait forever for an agent that doesn't list its plugins ([#175](https://github.com/chocs-cat/tack/issues/175)) ([c1c7fd0](https://github.com/chocs-cat/tack/commit/c1c7fd09169f2e39587c73d029a9e3eb2d7660ed)), refs [#156](https://github.com/chocs-cat/tack/issues/156)
* **tui:** say plainly what the Global and Projects views are ([#173](https://github.com/chocs-cat/tack/issues/173)) ([5509ddb](https://github.com/chocs-cat/tack/commit/5509ddba4415104931da5aa0c3081caa0f07d697))

## [0.10.0](https://github.com/chocs-cat/tack/compare/v0.9.1...v0.10.0) (2026-12-26)


### ⚠ BREAKING CHANGES

* `tack doctor` always checks the repository you are in, so it can exit 1 where it found nothing before (`--global-only` leaves projects out); and `projects.exclude` now wins over `projects.roots`, so a repository listed in both is no longer checked.

### Features

* status, doctor, help and docs by scope, Global and Projects ([#164](https://github.com/chocs-cat/tack/issues/164)) ([a0cfe12](https://github.com/chocs-cat/tack/commit/a0cfe12886e68ad57b81828791760caaabe92a56))
* tack fix, which applies a project's fixes after asking ([#159](https://github.com/chocs-cat/tack/issues/159)) ([ab08457](https://github.com/chocs-cat/tack/commit/ab084571514abdddce52b4511c5bd84e0e73d751))
* **tui:** a Global view that says what needs attention and what fixes it ([#171](https://github.com/chocs-cat/tack/issues/171)) ([7ef4158](https://github.com/chocs-cat/tack/commit/7ef41583e54dcf0c126e422c977c9a8911203546)), refs [#169](https://github.com/chocs-cat/tack/issues/169)
* **tui:** a Projects view that shows and fixes each project ([#167](https://github.com/chocs-cat/tack/issues/167)) ([498e51c](https://github.com/chocs-cat/tack/commit/498e51c0081543dafe7a0b9e57371c6b43b76371)), refs [#165](https://github.com/chocs-cat/tack/issues/165)

## [0.9.1](https://github.com/chocs-cat/tack/compare/v0.9.0...v0.9.1) (2026-12-25)


### Bug Fixes

* end in one line, not a traceback, on Ctrl-C, unwritable files and unknown homes ([#151](https://github.com/chocs-cat/tack/issues/151)) ([0470dd6](https://github.com/chocs-cat/tack/commit/0470dd6a85d46e6d447eb6707f5c29aea9614a14)), refs [#143](https://github.com/chocs-cat/tack/issues/143) [#136](https://github.com/chocs-cat/tack/issues/136) [#121](https://github.com/chocs-cat/tack/issues/121)

## [0.9.0](https://github.com/chocs-cat/tack/compare/v0.8.0...v0.9.0) (2026-12-24)


### Features

* **cli:** add tack config to read and change the manifest's settings ([#120](https://github.com/chocs-cat/tack/issues/120)) ([ba4095f](https://github.com/chocs-cat/tack/commit/ba4095f8691ffceff617b7750b2e86411a509814)), refs [#17](https://github.com/chocs-cat/tack/issues/17)
* deploy tack's own plugin with tack add --shipped ([#130](https://github.com/chocs-cat/tack/issues/130)) ([49dd480](https://github.com/chocs-cat/tack/commit/49dd480b8e8ed292fdce4f9fca6e8262afcbf892))
* notice new tack releases, and upgrade from the TUI ([#144](https://github.com/chocs-cat/tack/issues/144)) ([83d5757](https://github.com/chocs-cat/tack/commit/83d5757b786c2bb9a872e2e09cb0a987e5a97206)), refs [#125](https://github.com/chocs-cat/tack/issues/125) [#140](https://github.com/chocs-cat/tack/issues/140)
* offer tack's own plugin, switch to it and keep it current ([#134](https://github.com/chocs-cat/tack/issues/134)) ([8d63c1f](https://github.com/chocs-cat/tack/commit/8d63c1fa51676bd91e77e8a7e328b4a0776dc8b0)), refs [#124](https://github.com/chocs-cat/tack/issues/124)
* upgrade tack with tack upgrade ([#138](https://github.com/chocs-cat/tack/issues/138)) ([e3ccb52](https://github.com/chocs-cat/tack/commit/e3ccb52bf3414dfd4964aebb0947fef695815dc6))


### Bug Fixes

* **config:** keep a symlinked manifest or lockfile a symlink when tack writes it ([#134](https://github.com/chocs-cat/tack/issues/134)) ([8d63c1f](https://github.com/chocs-cat/tack/commit/8d63c1fa51676bd91e77e8a7e328b4a0776dc8b0))
* **sync:** leave a changed plugin that is disabled in Codex off until it is enabled ([49dd480](https://github.com/chocs-cat/tack/commit/49dd480b8e8ed292fdce4f9fca6e8262afcbf892))

## [0.8.0](https://github.com/chocs-cat/tack/compare/v0.7.2...v0.8.0) (2026-12-22)


### Features

* **tui:** show skills and plugins in one tab, by source ([#114](https://github.com/chocs-cat/tack/issues/114)) ([93330e7](https://github.com/chocs-cat/tack/commit/93330e75ba100562d6872232eaefaf34c705d5e2))


### Bug Fixes

* **config:** an empty harnesses list is an error ([#111](https://github.com/chocs-cat/tack/issues/111)) ([0c73daf](https://github.com/chocs-cat/tack/commit/0c73dafe6c3c2d1f14fd1da057f96f3987150bce)), refs [#31](https://github.com/chocs-cat/tack/issues/31)
* **tui:** refreshing stops the running fetch instead of waiting for it ([#109](https://github.com/chocs-cat/tack/issues/109)) ([4d9bd68](https://github.com/chocs-cat/tack/commit/4d9bd6822b86550403c71aa23be84431c247e784)), refs [#89](https://github.com/chocs-cat/tack/issues/89)

## [0.7.2](https://github.com/chocs-cat/tack/compare/v0.7.1...v0.7.2) (2026-12-18)


### Performance

* read each plugin clone's state once in doctor and the TUI ([#104](https://github.com/chocs-cat/tack/issues/104)) ([0e9f3f2](https://github.com/chocs-cat/tack/commit/0e9f3f282dcf5f61c5f2ada037db4d57bf91aed2)), refs [#56](https://github.com/chocs-cat/tack/issues/56)

## [0.7.1](https://github.com/chocs-cat/tack/compare/v0.7.0...v0.7.1) (2026-10-31)


### Bug Fixes

* trust the chocs-cat tap before installing from it ([#96](https://github.com/chocs-cat/tack/issues/96)) ([e001e81](https://github.com/chocs-cat/tack/commit/e001e81272a2bf8ddc0099b6598c8048583888ba))

## [0.7.0](https://github.com/chocs-cat/tack/compare/v0.6.2...v0.7.0) (2026-10-31)


### Features

* **instructions-setup:** leave decision logs to the workflow that uses one ([#93](https://github.com/chocs-cat/tack/issues/93)) ([4be767f](https://github.com/chocs-cat/tack/commit/4be767f3cc53a876095bff4a6082081e13addfd3))

## [0.6.2](https://github.com/chocs-cat/tack/compare/v0.6.1...v0.6.2) (2026-10-28)


### Bug Fixes

* **tui:** quitting stops the upstream fetch ([#91](https://github.com/chocs-cat/tack/issues/91)) ([c8be0e7](https://github.com/chocs-cat/tack/commit/c8be0e7faacb80197903256237b6c021cd883bd0)), closes [#10](https://github.com/chocs-cat/tack/issues/10)

## [0.6.1](https://github.com/chocs-cat/tack/compare/v0.6.0...v0.6.1) (2026-10-27)


### Bug Fixes

* **doctor:** report a hook file two harnesses list as unreadable once ([#87](https://github.com/chocs-cat/tack/issues/87)) ([8a9c5f7](https://github.com/chocs-cat/tack/commit/8a9c5f7e9a4d7600df07cc2ca77fc13deff0ed8a)), closes [#83](https://github.com/chocs-cat/tack/issues/83)

## [0.6.0](https://github.com/chocs-cat/tack/compare/v0.5.2...v0.6.0) (2026-10-26)


### Features

* **doctor:** report a plugin a project sets for one agent only ([#82](https://github.com/chocs-cat/tack/issues/82)) ([5aeaaef](https://github.com/chocs-cat/tack/commit/5aeaaef1067a1f5c6c9d530fd57a47f8a3516832)), closes [#24](https://github.com/chocs-cat/tack/issues/24)
* **doctor:** report skills a deployed plugin also carries ([#79](https://github.com/chocs-cat/tack/issues/79)) ([f269720](https://github.com/chocs-cat/tack/commit/f269720ece1a09ec74864f3784e86caa52c46947)), closes [#25](https://github.com/chocs-cat/tack/issues/25)

## [0.5.2](https://github.com/chocs-cat/tack/compare/v0.5.1...v0.5.2) (2026-10-20)


### Bug Fixes

* run the agents' CLIs in a session of their own ([#74](https://github.com/chocs-cat/tack/issues/74)) ([02701b5](https://github.com/chocs-cat/tack/commit/02701b5985b7934f7884839babe5a6d3441ab407)), closes [#72](https://github.com/chocs-cat/tack/issues/72)

## [0.5.1](https://github.com/chocs-cat/tack/compare/v0.5.0...v0.5.1) (2026-10-20)


### Bug Fixes

* **tui:** leave the skills line out of a plugin-only source's detail ([#70](https://github.com/chocs-cat/tack/issues/70)) ([5d0053d](https://github.com/chocs-cat/tack/commit/5d0053d7c045837d1ff855e6570eaccc56913aa3)), closes [#52](https://github.com/chocs-cat/tack/issues/52) [#60](https://github.com/chocs-cat/tack/issues/60)

## [0.5.0](https://github.com/chocs-cat/tack/compare/v0.4.0...v0.5.0) (2026-10-10)


### Features

* **skills:** ship instructions-setup ([#66](https://github.com/chocs-cat/tack/issues/66)) ([1e75a94](https://github.com/chocs-cat/tack/commit/1e75a94706ef9c73b3583e8dd16b15d1dc52761a))

## [0.4.0](https://github.com/chocs-cat/tack/compare/v0.3.0...v0.4.0) (2026-10-09)


### Features

* **cli:** `tack add --plugin` selects plugins (P0001-C08) ([#48](https://github.com/chocs-cat/tack/issues/48)) ([d51ff10](https://github.com/chocs-cat/tack/commit/d51ff10ff3d93bbeebe0ec53d73d001aa02ad7e3)), closes [#46](https://github.com/chocs-cat/tack/issues/46) [#47](https://github.com/chocs-cat/tack/issues/47)
* deploy plugins from other repositories (P0001-C11) ([#55](https://github.com/chocs-cat/tack/issues/55)) ([c954779](https://github.com/chocs-cat/tack/commit/c954779456a2c72890baaa026ccb6ce481d11a2b)), closes [#54](https://github.com/chocs-cat/tack/issues/54)
* doctor audits plugins (P0001-C06) ([#41](https://github.com/chocs-cat/tack/issues/41)) ([32ca329](https://github.com/chocs-cat/tack/commit/32ca329e0f44569b9d58e9670b7f8812b820a937))
* outdated tracks plugins (P0001-C07) ([#45](https://github.com/chocs-cat/tack/issues/45)) ([5998bac](https://github.com/chocs-cat/tack/commit/5998bac6c9eac51f29cd1e6ada3abdb58429def3)), closes [#44](https://github.com/chocs-cat/tack/issues/44)
* show and diff plugins from other repositories (P0001-C12) ([#58](https://github.com/chocs-cat/tack/issues/58)) ([1ed0853](https://github.com/chocs-cat/tack/commit/1ed0853458b4706f79e6882ca12b882367d87595))
* status shows plugin states (P0001-C05) ([#37](https://github.com/chocs-cat/tack/issues/37)) ([0b78ae1](https://github.com/chocs-cat/tack/commit/0b78ae13d8350adbb84239a786478d1bd04acf09)), closes [#35](https://github.com/chocs-cat/tack/issues/35)
* sync deploys plugins to Claude Code and Codex (P0001-C04) ([#34](https://github.com/chocs-cat/tack/issues/34)) ([5f4cd60](https://github.com/chocs-cat/tack/commit/5f4cd60b0d68ec80d3be92a4840538e00a8ea83d))
* **tui:** a Plugins tab (P0001-C09) ([#50](https://github.com/chocs-cat/tack/issues/50)) ([d0d10e6](https://github.com/chocs-cat/tack/commit/d0d10e63092c68c17f35f3a664522afc693d7b3f)), closes [#43](https://github.com/chocs-cat/tack/issues/43) [#49](https://github.com/chocs-cat/tack/issues/49)

## [0.3.0](https://github.com/chocs-cat/tack/compare/v0.2.0...v0.3.0) (2026-09-28)


### Features

* ship an agent skill for tack ([#19](https://github.com/chocs-cat/tack/issues/19)) ([615f7e6](https://github.com/chocs-cat/tack/commit/615f7e6c7b244c5b7048ea5b820c2b883794b273))
* **tui:** open on the Skills tab and stay there ([#18](https://github.com/chocs-cat/tack/issues/18)) ([ba1f298](https://github.com/chocs-cat/tack/commit/ba1f298eaa83e77c03c9c08f008b7331439686ea))

## [0.2.0](https://github.com/chocs-cat/tack/compare/v0.1.0...v0.2.0) (2026-09-28)


### Features

* **tui:** a Settings screen for the manifest ([#16](https://github.com/chocs-cat/tack/issues/16)) ([5d5a1c7](https://github.com/chocs-cat/tack/commit/5d5a1c70ceb1941cb37c14a4e4935b4dc8a3a063))
* **tui:** group the Skills table by source ([#15](https://github.com/chocs-cat/tack/issues/15)) ([5f3a09e](https://github.com/chocs-cat/tack/commit/5f3a09e46e2f8c0983eb4cfef335526fb6a0143b))
* **tui:** show the version and the manifest's path in the header ([#9](https://github.com/chocs-cat/tack/issues/9)) ([dac7bd0](https://github.com/chocs-cat/tack/commit/dac7bd05ceb32969e204d95c780c50662d2b5170))
* **tui:** sort the Skills table by any column ([#13](https://github.com/chocs-cat/tack/issues/13)) ([2f5cb52](https://github.com/chocs-cat/tack/commit/2f5cb5229df2e9bcca0a3e8859fbf1dbb5cd67be))


### Bug Fixes

* **tui:** keep the header one line when clicked ([#7](https://github.com/chocs-cat/tack/issues/7)) ([33b7d10](https://github.com/chocs-cat/tack/commit/33b7d1040def57578569f2da36f85fd987d5b89c))
* **tui:** stop late tab events from undoing the tab pick or swapping tabs ([#14](https://github.com/chocs-cat/tack/issues/14)) ([4964a11](https://github.com/chocs-cat/tack/commit/4964a1150ebe704cead455bd06fc7a6405389487))

## 0.1.0 (2026-09-27)


### Features

* install tack from PyPI or Homebrew ([33d716d](https://github.com/chocs-cat/tack/commit/33d716d7c3e4f45d9d4457de4c7e2ab31c0b40ad))
