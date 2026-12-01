# Báo cáo Lab Day 17 — Agent Knowledge Base

**Họ tên:** Cung Đức Anh · **MSSV:** 2A202603814 · **Provider / model:** `LLM_PROVIDER=openai` (OpenRouter), `MODEL_STRONG=openai/gpt-6-luna-pro`, `MODEL_FAST=openai/gpt-4o-mini`

## 0. Đọc repo (mục 0.1)

1. **Vì sao benchmark công bằng? Token của các thread song song:** Mọi hệ thống đều gọi qua cùng hàm `kb/llm.py:chat()` (cùng client, model, `max_tokens`, và cache theo content-hash tại `out/cache/llm_cache.jsonl`), chỉ khác ngữ cảnh đưa vào prompt. Mỗi worker thread dùng `threading.local()` riêng để đếm `Usage`; trong `imap()`, sau khi worker xong, `_merge(parent, child)` dưới `_lock` sẽ cộng dồn token và latency về bộ đếm của thread gọi.
2. **Metadata của một trang trong `data/raw/`:** Gồm `url`, `title`, `section`, `prev`, `next`, `links`, `symbols` (và `slug`, `markdown` khi đọc bằng `read_page()`). `links`/`prev`/`next` được dùng ở `agentic_rag.py` (`follow_links`) và lớp deterministic của KG (`LINKS_TO`, `NEXT`); `symbols` dùng ở lớp deterministic (`MENTIONS`, `MEMBER_OF`).
3. **Các loại câu hỏi trong `data/questions.json` (25 câu):** `single_hop` (13), `multi_hop` (4), `cross_component` (3), `aggregation` (2), `unanswerable` (2), `conflict` (1). Dự đoán `flat` sẽ yếu ở `multi_hop`, `cross_component`, `conflict` và `aggregation` vì chỉ lấy top-k chunk một lần.

## 1. Khám phá corpus

| Section | Số trang |
|---|---:|
| `timeline-js` | 24 |
| `timeline-react` | 21 |
| `examples` | 13 |
| `features` | 12 |
| `installing` | 10 |
| `basics` | 8 |
| `best-practices` | 7 |
| `integrations` | 6 |
| `about` | 5 |
| `graph-nexus` | 3 |
| `site` | 1 |

Trang dài nhất / ngắn nhất: `graph-nexus-timeline-js-api` (41,246 ký tự) / `examples-teammessages` (105 ký tự) · Số cặp gần trùng khác section (Jaccard shingle 5 từ ≥ 0.5): **15 cặp** (`timeline-js-*` vs `timeline-react-*`) · Top symbol: `Chart.load` (12), `Chart.layout` (10), `Chart.foreground` (8).

**Nhận xét:** Corpus có 15 cặp trang gần như trùng nhau giữa `timeline-js` và `timeline-react`, dễ làm top-k của chunk retrieval bị chiếm chỗ bởi các bản sao. Ngoài ra, nhiều tính năng quan trọng (như PDF export, phụ thuộc bên thứ ba, hoặc kết hợp 3D/map mode) có thông tin rải ở nhiều trang khác nhau, thậm chí mâu thuẫn nhau giữa trang `features` và `integrations`/`about`.

## 2. Chunking, BM25, flat RAG

| Câu hỏi | Gold page | `fixed` top-6 có gold? | `heading` top-6 có gold? |
|---|---|---|---|
| `q01` | `graph-nexus-integrations-webgl` | Có | Có |
| `q06` | `graph-nexus-features-graph-centrality`, `...-self-links` | Có | Có |
| `q09` | `graph-nexus-basics-combos`, `...-map-mode` | Có | Có |
| `q11` | `graph-nexus-about-security`, `...-pdf-export`, `...-third-party-libraries` | Có | Có |
| `q15` | `graph-nexus-features-3d-view` | Có | Có |
| `q21` | `graph-nexus-integrations-webgl` | Có | Có |

**Vai trò breadcrumb và tokenizer:** Breadcrumb (`Title > H2 > H3`) giữ ngữ cảnh phân cấp cho mọi chunk con, giúp BM25 khớp được tên tính năng/trang ngay cả khi đoạn nội dung bên dưới không lặp lại tiêu đề. Tokenizer tách `dotted.names` và `camelCase` (`GraphNexus.webGLSupport` → `graph`, `nexus`, `web`, `gl`, `support`) giúp truy vấn bằng ngôn ngữ tự nhiên khớp chính xác với tên hàm/thuộc tính API.

## 3. Agentic loop

| Câu | Số bước | Chuỗi hành động | Dừng vì |
|---|---:|---|---|
| `q01` (dừng bước 1) | 1 | `answer()` | `sufficient=True` ngay từ search đầu |
| `q09` | 1 | `answer()` | `sufficient=True` ngay từ search đầu |
| `q24` (unanswerable) | 2 | `search("Nexus license cost per developer seat")` (+1) → `search("Nexus commercial license cost per developer seat")` (+0) | Bị kẹt (`added=0`), `sufficient=False` |
| `q25` (unanswerable) | 2 | `search("install nexus svelte")` (+1) → `search("install nexus svelte")` (+0) | Bị kẹt (`added=0`), `sufficient=False` |

**Chi phí so với flat:** `agentic` tốn trung bình **2.2** LLM calls/câu (4,987 in / 311 out tokens, $0.0004/câu, 6.52s) so với `flat` **1.0** call/câu (4,698 in / 330 out tokens, $0.0003/câu, 5.00s), đổi lại tăng accuracy từ **84%** lên **88%**.

## 4. Compiled wiki

- **Dòng `CONFLICT:` tìm được (14 dòng trong `data/wiki/_lint.md`), tiêu biểu tại `data/wiki/export.md`:**
  > `CONFLICT: PDF export needs no dependency; the PDF writer is built into Nexus [graph-nexus-features-pdf-export] vs PDF export uses PDFKit and can also use SVG-to-PDFKit [graph-nexus-integrations-third-party-libraries].`
  Kiểm tra trên trang gốc xác nhận đúng hai trang này mâu thuẫn trực tiếp về việc PDF export có cần PDFKit hay không.
- **Chi phí index wiki (`out/index_costs.json`):** **127** lời gọi, **421,223** token vào / **96,685** token ra, **$0.0651** (tìm ra 16 near-duplicates, 22 trang chủ đề).

## 5. Knowledge graph

| Loại node / quan hệ | Số lượng | Lớp |
|---|---:|---|
| Nodes: `Symbol` (266), `Page` (110), `Object` (11), `Section` (11) | 398 | `deterministic` |
| Nodes: `Feature` (75), `Value` (49), `Option` (44), `Component` (36), `Method` (34), `Mode` (23), `Library` (12), `Event` (6) | 279 | `llm` |
| Edges: `MENTIONS` (434), `LINKS_TO` (347), `MEMBER_OF` (256), `IN_SECTION` (110), `NEXT` (95) | 1,242 | `deterministic` |
| Edges: `CONFIGURED_BY` (91), `PART_OF` (81), `REQUIRES` (55), `DEFAULT_IS` (31), `ALTERNATIVE_TO` (15), `IGNORES` (9), `REPLACED_BY` (2), `INCOMPATIBLE_WITH` (1) | 285 | `llm` |
| Edges: `MENTIONED_IN` (419), `RELATED` (316) | 735 | `derived` |

- **Tỉ lệ triple bị loại:** sai ontology **0.0%**, sai evidence **0.0%** (285/285 triple từ cache `MODEL_STRONG` đều hợp lệ).
- **3 triple hữu ích nhất:** `chart.load -[REQUIRES]-> GraphNexus.create` `[graph-nexus-basics-chart-basics]`; `map mode -[REQUIRES]-> Leaflet` `[graph-nexus-about-security]`; `PDF export -[REQUIRES]-> PDFKit` `[graph-nexus-about-security]`.
- **1 triple nhiễu lọt qua bộ lọc:** `Custom shaped nodes -[CONFIGURED_BY]-> w` `[examples-advancednodestyles]` — lọt qua vì `w` là tên thuộc tính hợp lệ theo ontology `Option` và xuất hiện nguyên văn trong đoạn code ví dụ của trang.

## 6. GraphRAG

- **`q11` subgraph vs flat top-6:** GraphRAG đưa vào 6 trang: `graph-nexus-features-pdf-export`, `...-plain-javascript`, `...-rollup`, `...-webpack`, `graph-nexus`, `...-timeline-react-export` (chỉ có 1/3 trang gold so với 3/3 của `flat` top-6 vì thiếu `third-party-libraries` và `about-security`).
- **Tác động của hub cut-off (`HUB_DEGREE=40`):** Với `q11`, giữ `HUB_DEGREE=40` thu được **85 nodes / 188 edges**; nếu bỏ hub cut-off, đồ thị phình lên **189 nodes / 385 edges** (> 2×), kéo theo nhiều trang không liên quan làm loãng context.

## 7. Benchmark

25 câu hỏi · `MODEL_STRONG=openai/gpt-6-luna-pro` ($0.05 / $0.25 per 1M) · `MODEL_FAST=openai/gpt-4o-mini` ($0.15 / $0.60 per 1M). Đã bổ sung **Global summaries (Louvain)** (`kb/global_search.py`, 17 cộng đồng, $0.0044) vào `graph` và `hybrid`.

| system | accuracy | gold-page recall | latency (s) | LLM calls | tokens in / out | cost / q (USD) | errors |
|---|---:|---:|---:|---:|---:|---:|---:|
| `closed_book` | 30% | 0% | 15.63 | 1.0 | 2957 / 1606 | 0.0005 | 0 |
| `flat` | 84% | 93% | 5.00 | 1.0 | 4698 / 330 | 0.0003 | 0 |
| `agentic` | 88% | 92% | 6.52 | 2.2 | 4987 / 311 | 0.0004 | 0 |
| `wiki` | 44% | 100% | 4.95 | 1.0 | 6254 / 329 | 0.0004 | 0 |
| `graph` | 68% | 59% | 4.49 | 1.0 | 10434 / 250 | 0.0006 | 0 |
| **`hybrid`** | **90%** | **96%** | 6.23 | 1.0 | 11310 / 344 | 0.0007 | 0 |

1. **Hệ thống thắng theo loại câu:** `hybrid` dẫn đầu tổng thể (**90%**); `agentic` mạnh nhất ở `single_hop` (**96%**); `wiki` thắng tuyệt đối ở `conflict` (`q11`: **100%** vs 50% của các hệ thống khác nhờ mục `CONFLICT:` biên dịch sẵn); `graph` và `hybrid` đạt **100%** ở `aggregation` (`q07`, `q21`) và `unanswerable` (`q24`, `q25`).
2. **Recall và Accuracy:** Recall cao không đảm bảo accuracy cao — `wiki` đạt **100%** gold-page recall nhưng accuracy chỉ **44%** vì bài tổng hợp đã nén/lược mất chi tiết cụ thể ở câu `single_hop` (`q01`, `q04`, `q07`, `q09`). Ngược lại, `q11` (`flat`) đạt 100% recall nhưng chỉ được 0.5 điểm vì generator chỉ trích một phía mà không nêu mâu thuẫn.
3. **Điểm hoà vốn:** `flat` tốn $0.0003/câu, rẻ hơn cả `wiki` ($0.0004/câu) và `hybrid` ($0.0007/câu) ở mức truy vấn lẫn không tốn phí index ($0.0651 / $0.1087). Vì vậy **không có điểm hoà vốn** về chi phí token; đầu tư index wiki/graph chỉ hợp lý để đổi lấy độ chính xác (như `hybrid` 90%, `wiki` phát hiện mâu thuẫn).
4. **Kiểm tra tay 5 câu của judge & ý nghĩa thống kê:** Kiểm tra tay 5 câu (`flat q01`=1.0, `flat q11`=0.5, `agentic q09`=0.5, `graph q25`=1.0, `hybrid q07`=1.0) cho tỷ lệ đồng ý **5/5**. Tuy nhiên, judge dùng cùng model với generator nên vẫn có rủi ro thiên lệch tự ưu tiên văn phong dài hoặc cách diễn đạt quen thuộc. Với cỡ mẫu 25 câu, bootstrap 1,000 lần cho hiệu `hybrid - flat` có `mean = +0.060`, **95% CI = `[-0.040, +0.180]`** (chứa 0), nên chênh lệch +6% chưa đủ ý nghĩa thống kê.

**Giới hạn:** Cỡ mẫu nhỏ (25 câu, nhóm `conflict` chỉ có 1 câu), 1 lần chạy (cache response), judge dùng cùng model với generator, và giá token OpenRouter khá thấp khiến chi phí tuyệt đối nhỏ.

## 8. Khuyến nghị

> *"Với một bộ tài liệu SDK thật của công ty, tôi sẽ chọn **Hybrid RAG (`flat` BM25 + `graph` có Louvain community summaries)** làm hệ thống trả lời chính, kết hợp chạy định kỳ bước **Compiled Wiki lint** để phát hiện mâu thuẫn tài liệu, vì `hybrid` đạt accuracy cao nhất (90%, 96% recall, 100% ở `aggregation` và `unanswerable`), trong khi `flat` BM25 đảm bảo chi phí thấp ($0.0003–0.0007/câu) và độ trễ ổn định (~5–6s) mà không bị mất chi tiết như wiki thuần."*
