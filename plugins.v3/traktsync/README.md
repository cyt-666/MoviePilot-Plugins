# TraktSync

TraktSync 将单一管理员 Trakt 账户的 Watchlist 和已选择的个人列表作为 MoviePilot 订阅来源，并提供榜单、个人数据、播出日历及安全写入 MCP 工具。

当前 V3 版本为 `1.2.0`。管理员可以通过 MCP 修改 Trakt Watchlist、创建个人列表，以及添加或移除列表条目。

V3 实现通过 `media_source` 与 `media_id` 传递 MoviePilot 媒体身份；旧版同步历史会在插件初始化时幂等迁移，无法确认来源的记录会保留不变。

接口语义以 Trakt 当前官方契约为准：[Sync](https://github.com/trakt/trakt-api/blob/master/projects/api/src/contracts/sync/index.ts)、[电影](https://github.com/trakt/trakt-api/blob/master/projects/api/src/contracts/movies/index.ts)、[剧集](https://github.com/trakt/trakt-api/blob/master/projects/api/src/contracts/shows/index.ts)、[日历](https://github.com/trakt/trakt-api/blob/master/projects/api/src/contracts/calendars/index.ts) 和 [个人列表](https://github.com/trakt/trakt-api/blob/master/projects/api/src/contracts/users/subroutes/userLists.ts)。

## 同步行为

- 定时任务先读取 `/sync/last_activities`，未变化的来源不会重复拉取；活动接口失败时执行完整来源刷新，并继续跳过已完成条目。
- 手动“立即同步”忽略活动时间并强制刷新远程来源，但只处理新增、失败或尚未完成的电影和整剧。
- 从旧版升级时会将既有同步历史迁移到新的来源状态，避免首次运行重新处理全部 Watchlist；旧订阅会按兼容媒体 ID 回退检查。
- 每个来源按“来源类型、列表 ID、媒体类型、Trakt ID”独立记录处理状态。跨来源重复条目会分别记为已处理，但 MoviePilot 中只会存在一份订阅。
- 从 Trakt 移除条目只清理该来源的处理状态，不删除 MoviePilot 订阅；重新加入后可以再次检查。
- 季和单集可由 MCP 浏览，但不会创建 MoviePilot 订阅。
- 识别或订阅失败的条目保留为待重试状态。同步历史只用于展示，不参与运行时去重；“已存在”不会重复追加相同来源的历史。
- 日志会记录手动任务入队、同步模式、各来源统计、新增订阅和最终汇总，不输出账户 UUID、Token 或请求头。

## MCP 工具

### 查询工具

- `get_trakt_lists`：公开查询 popular、trending、anticipated、watched、collected 和电影 boxoffice；recommended 需要管理员身份与 OAuth。
- `get_trakt_personal_data`：管理员查询 watchlist、collection、history、up_next 和 stats。
- `get_trakt_custom_lists`：管理员查询个人列表目录及 movie、show、season、episode 条目，并显示 `selected_for_sync`。
- `get_trakt_calendar`：查询 `my` 或 `all` 的 shows、movies、new_shows、season_premieres、finales 和 dvd 日历。公开日历允许普通 Agent 查询；个人日历要求管理员和 OAuth。个人剧集结果附带 MoviePilot 逐集状态。

### 写入工具

- `manage_trakt_watchlist`：向当前 OAuth 账户的 Watchlist 添加条目，或从中移除条目。
- `manage_trakt_custom_lists`：创建个人列表，或添加、移除列表条目。创建列表时可以同时添加条目；如果第二步失败，插件会保留并返回已创建的列表。

两个写入工具均要求管理员身份，并带有 MoviePilot 的 `write`、`admin` 和 `media` 标签。MoviePilot MCP 关闭写操作或未授予写权限时，不会向客户端暴露这些工具。

每次写入最多包含 100 个条目。单次调用可以混合电影、剧集、季度和单集。条目按媒体类型与 ID 组合去重，并支持以下 ID：

| 媒体类型 | Trakt | TMDB | IMDb | TVDB |
| --- | --- | --- | --- | --- |
| 电影 | 支持 | 支持 | 支持 | 不支持 |
| 剧集 | 支持 | 支持 | 支持 | 支持 |
| 季度 | 支持 | 支持 | 不支持 | 支持 |
| 单集 | 支持 | 不支持 | 不支持 | 支持 |

上述范围与 Trakt 当前请求契约一致。每个条目至少提供一种受支持的 ID。

六个工具统一返回：

```json
{
  "success": true,
  "meta": {
    "pagination": {},
    "cached": false,
    "stale": false
  },
  "data": []
}
```

响应不会包含 OAuth Token、邮箱、账户 UUID、Client Secret 或 Authorization 请求头。

写入响应的 `meta` 会提供请求数量、去重后数量、实际变更数量、已存在数量、未找到数量和部分成功状态。Trakt 返回 `existing` 时，插件按幂等成功处理；返回 `not_found` 时，`success` 为 `false`，已有部分条目完成时同时返回 `partial=true`。

## 写入与同步

- 写入只修改当前管理员 OAuth 账户，不接受外部用户名或账户标识。
- 写入成功后，插件只清理当前账户中受影响的 Watchlist、Up Next、个人列表目录或列表条目缓存。
- 写入不会修改 `last_activities`、来源同步状态或列表选择，也不会立即创建 MoviePilot 订阅。
- 已启用的 Watchlist 和已选择的个人列表仍按原周期同步。用户也可以在详情页点击“立即同步”。
- 创建的新列表默认不选为同步来源。需要订阅其中的电影或整剧时，请在插件详情页手动选择。
- 写请求仅在 OAuth 返回 401 时刷新 Token 并重试一次。429、420、5xx 和网络错误不会自动重试。

## 缓存

- 公开榜单：6 小时。
- recommended、个人数据、自定义列表条目和日历：15 分钟。
- 自定义列表目录：1 小时。

缓存按规范化端点和参数保存，个人缓存键包含账户 UUID。实时请求失败时，如存在旧数据，会返回旧缓存并在 `meta.stale` 标记为 `true`。切换 Trakt 账户会清理旧账户缓存、列表选择和同步状态。

## 个人剧集日历

- 详情页默认展示 MoviePilot 时区当天起未来 14 天的个人剧集，按本地日期分组。
- 状态优先级依次为已入库、下载中、待入库、未播出、已订阅和缺失；单个状态源失败时保留旧状态或显示“状态未知”，不会误标为缺失。
- 订阅和下载任务批量读取，媒体库按唯一 TMDB 剧集查询，最大并发数为 4。
- 日历保持只读，不会自动创建或删除 MoviePilot 订阅。
- 启用插件后每小时独立刷新一次；首次启用且没有快照时自动预取，也可以在详情页手动刷新。

## 详情页操作

详情页只读取本地状态。远程操作通过 MoviePilot Bearer 鉴权 API 执行：

- `POST /sync_now`
- `POST /cache/refresh`
- `POST /calendar/refresh`
- `POST /custom_lists/refresh`
- `POST /custom_lists/select`

自定义列表默认不选择，新增探索榜单开关默认关闭。


### Trakt 评论

- `get_trakt_comment`：按评论 ID 查看公开评论，或用 `mode=replies` 分页读取回复。
- `post_trakt_comment`：按媒体类型与 Trakt ID 发布评论，支持电影、剧集、季、单集和片单。
- `reply_trakt_comment`：回复现有顶层评论，不能回复一条回复。

发布与回复使用已授权的管理员 OAuth 账户，遵循 MoviePilot MCP 写权限。发布前让用户确认对象和原文；两种写操作均支持 `spoiler`。主评论不转发至外部社交平台。超时或无法确认发布结果时先到 Trakt 核对，不要直接重试。

### Trakt 评分

- `set_trakt_rating`：为单部电影、剧集、季或单集设置或修改评分。传 `media_type`（`movie`、`show`、`season` 或 `episode`）、对应的 `trakt_id`（不是 TMDB ID）和 1–10 的整数 `rating`。
- 仅在用户明确指定对象和分数时调用。用已配置的管理员 OAuth 账户写入；不会发表评论。返回无法确认时，先到 Trakt 查看评分，不要自动重试。
