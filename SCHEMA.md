# openlawtw schema v2 與靜態資料 API

入口為 /data/manifest.json，schemaVersion 固定為 2。此版為靜態檔案 API，沒有後端或 MCP server。

## 取得一部法規
manifest.laws[法規ID] 提供 url、sha256、bytes。取得該 URL 的 JSON，即為該部法規。URL 含完整 SHA-256；相同內容重建會得到相同 URL，可長期快取。/data/manifest.json 會隨部署版本更新。

每份 Law 保留原有 id、name、url、source、modified、effective、articles，並加入：
- schemaVersion：2。
- contentHash：規範化文件內容的 SHA-256，排除抓取時間、批次日期與編輯備註。
- sourceRecordId：查找來源觀測資料的鍵。既有中央快照沿用 CF／CM 的 XML 批次觀測；另行新增且具有 `provenance.sources[id].bulkKey` 的中央法規指向該法規 ID，保留此次取得來源的觀測日期。其 SHA-256 仍是 `bulkKey` 指定的完整 XML 檔雜湊，不是逐部原始檔雜湊。
- version.observedAt：本庫首次觀測這一內容版本的時間。
- version.previousContentHash：上次已記錄內容；初始基準為 null。
- version.officialModified、effectiveDate：來源所列法規整體日期，不能當作各條修正日。

法規文字沒有整份 search.json 複本。manifest.indexes 是分片倒排索引；中央依穩定 ID 雜湊分成 16 組，地方按縣市，函釋按 ID 區間。encoding=gzip 的 .bin 為明確壓縮資料，先校驗下載位元組的 sha256，再 gzip 解壓為 JSON。不同輸出主機不需猜測 .gz 的 HTTP 編碼。

## 條、項、款、目
Article 仍有 no、text、path，另有穩定 id、anchor、contentHash、officialAmendedAt 與 structure。文字原樣保留；officialAmendedAt 目前為 null，來源沒有逐條修正日。

```json
{
  "id": "D0070115/a:164-1",
  "anchor": "a-164-1",
  "no": "第 164-1 條",
  "structure": {
    "status": "parsed",
    "method": "moj-xml-line-boundaries-v1",
    "units": [
      {
        "id": "D0070115/a:164-1/p:1",
        "kind": "paragraph",
        "number": 1,
        "start": 0,
        "end": 216,
        "children": []
      }
    ]
  }
}
```

上例只示意第一項；實際 children 包含三款。單位 ID 依條號與項款序位組成，不因文字調整改號。start/end 為原文的 UTF-16 半開區間，與 JavaScript string.slice 相同。Python 消費端要轉成 UTF-16 索引，不能直接視為 Unicode code point。

只對可確認的中央 XML 行界與連續列款解析；含表格、縮排續行、異常列款或地方 HTML 混合換行時保留 unparsed、空 units 與 reason。禁止為不明段落補造第幾項。

分享網址範例：
```text
/laws/D0070115.html#a-164-1-p-1-i-2
```

v0.9.0 使用上方獨立頁面網址，舊的 `#law=…&article=…&unit=…` 仍可讀取。每頁保留所有已確認的條項款錨點。

條號增刪仍保留官方 no；不代表舊版本同一序位永遠有同義內容。引用時應附本庫版本與官方網址。

## 函釋與相關目錄
manifest.rulings 的鍵為 floor(Number(id)/256)，每片是該 ID 區間的完整 Ruling 陣列。區間固定，新增資料不會令後面所有分片移位。
v0.8.1 新增 manifest.rulingCounts，指向獨立的 `{[lawId]: {total, articles: {[normalizedArticleNo]: count}}}` 筆數表。total 依官方函釋 ID 計數；同一函釋重複引用同一條只計一次，不同 ID 的同字號仍分別計數。零筆的法規也有紀錄。本文分片不混入衍生函釋統計，函釋更新不會改變官方條文的內容雜湊。此表包含於每個離線包。

manifest.related[lawId] 是該法規的函釋摘要，summaryOnly=true、body 空字串僅代表摘要；開全文時必須依 id 載入正式紀錄。summaryOnly 未設定且 body 空白，才是官方僅提供主旨／字號的項目。manifest.rulingHeads 供全庫目錄，不能當作原文匯出。
閱讀條文先載入筆數表；只有使用者開啟函釋按鈕或分頁才下載 related，全文仍依需下載。
同 numberKey 保留多筆 ID；下載 UI 匯出會讀取所有全文分片。

## 來源與觀測歷史
manifest.provenance 指向原始來源檔雜湊。hashScope 明列 downloaded-xml-file、downloaded-html-file 或 downloaded-json-feed；它不是虛構的逐部原始檔雜湊。contentHash 與資料傳输檔 sha256 也各有不同用途。

data/history.json 是可提交至 Git 的觀測帳本；npm run snapshot 只在內容變更時增加紀錄，記錄變更條號與前後內容雜湊。v0.7 建立初始基準，不回填不存在的歷史。Git 保留原文版本；本版 UI 不提供完整修法紅綠比對。

## 條文歷次版本（條文時點查詢）
scripts/sync-law-versions.py 從全國法規資料庫「歷史法規」（LawOldVerList／LawOldVer）抓中央法規的歷次全文，寫到 public/data/law-versions/<pcode>.json，網址 /data/law-versions/<pcode>.json；index.json 是總表。manifest.lawVersions 列出每部法規的 url、sha256、bytes、versions（版本數）、oldest（最早版本的公布／發布日）、current、unknownEffective（施行日判斷不出的版本數）。這份清單只在 public/data/manifest.json，不進 App 內建的 runtime manifest，也不在離線包。網站表示完整舊條文自民國 90 年 4 月起提供，更早的修正只有沿革文字，所以最早一段的起日是該版本自己的施行日，不代表之前沒有條文。

每個檔：
- texts：{雜湊: 條文全文}。
- versions[]：依公布日排列，最後一筆 current=true 是現行版。promulgated 公布／發布日；effective 施行日；effectiveKnown 是否判斷得出；effectiveBasis 是沿革中這次修正的原文（含之後另以命令定施行日的紀錄）；exceptions {條號: 日期或 null} 是個別條文另定的施行日；changed {條號: 雜湊} 與 removed [條號] 是與前一版的差異（第一版完整列出），articleOrder 只在條號順序或集合改變時列出，articleCount 是條數。
- articles {條號: [段]}：每段 {from, fromKnown, to, toKnown, text, version}，表示這段條文自 from 起施行到 to 為止（to=null 且 toKnown=true 表示仍有效）。查某日有效的條文：找 from ≤ 該日 ≤ to 的那段，text 到 texts 取全文。

施行日規則：沿革寫「自公布／發布日施行」或沒寫時，依中央法規標準法第 13 條為公布日起算第三日；「自即日施行」為當日；寫明日期者照寫；「施行日期另定／由行政院定之」而沿革沒有後續命令的，effective／from 為 null、Known 為 false，不推測。只部分款項或「某某部分」先施行的條文也標 null。沿革中後令定施行日的會覆蓋前面的另定。文字只有標點、空白等差異且該次修正沒有列到該條的，不另起一段。較晚的修正比較早的修正先施行、較早那次從未生效的，那段不列在 articles，原文仍可從 versions 還原。條號是各版本當時的條號，法規全文修正改條號時不會自動對應。

地方法規：scripts/sync-local-versions.py 從各縣市法規系統（主管法規共用系統）的「歷史法規」（LawContentHistoryList／LawContentHistory）抓舊版全文，現行版取 public/data/laws.json，寫到 public/data/law-versions/<法規 ID>.json（例如 桃園市-GL001285.json，網址要 URL 編碼；manifest.lawVersions.laws[id].url 已編好）。格式同上，另有 region、currentHash（現行條文的雜湊，用來判斷有沒有新修正），source 是該法規的歷史法規列表頁。index.json 與 manifest.lawVersions 一起收中央與地方，每筆多 region、source、unsplit（無法切分條號的版本數）。
- promulgated 是歷史法規頁的異動（發布）日期。施行日：自治條例與名稱為規則、細則、辦法、綱要、標準、準則者，依地方制度法第 32 條為發布日起算第三日（條文定「自即日施行」為當日）；條文明定「自中華民國○年○月○日施行」且不早於這次發布日的，依該日期（早於發布日的是前一版留下的日期，不採用）；「施行日期另定」與要點、原則、規定等行政規則未明定日期的，effective 為 null、effectiveKnown=false，不推測。effectiveBasis 寫判斷依據。
- 舊版頁面是一整段文字，依「第 N 條／點」標題或行首「一、」切條；切不開的版本只存 fullText、不參與 articles 時間軸（目前只有官方頁面本身沒有條文的 4 個版本）。條號以現行版的寫法對應，對不上的寫成「第 N 條」。版本 name 只在當時名稱與現在不同時列出。
- 與中央相同，施行日前又被修正、從未生效的那一版不列在 articles，原文仍在 versions。
- observed=true 的版本不是取自歷史法規頁，而是本庫先前抓到的現行頁內容：縣市網站連不到時，修正後的舊現行版由本庫的檔案保留。
- 部分縣市網站拒絕國外連線，排程抓不到；這些縣市由臺灣的瀏覽器抓頁面後以 --import 匯入，連得到的網站每週以 --fetch --changed 只重抓現行條文有變的法規。南投縣、內政部主管法規系統的少數法規尚未收；臺北市、新北市用不同的法規系統，也尚未收。

## 常用大表（結構化）
data/structured-tables/<id>.json 是人工對照官方原文整理的大表，建置時（scripts/structured-tables.mjs）複製到 public/data/tables/<id>.json，總表 /data/tables/index.json；manifest.tables 列出每張表的 url、sha256、bytes、rows、source、stale。只在 public/data/manifest.json，不進 App 內建 manifest 與離線包。
- parking-59：建築技術規則建築設計施工編第 59 條停車空間設置標準表。rows 每類一列，urban／nonUrban 各有 exemptUpTo（免設面積）、perArea（超過部分每多少平方公尺一輛）與原文；說明（一）至（六）在 notes。
- accessible-parking-167-6：設計施工編第 167-6 條無障礙停車位數量表。rows {category, use, min, max, accessible}；超過 550 輛的列有 rule 原文與 base／per。
- live-load-17：建築構造編第 17 條活載重表。rows {class, className, group, groupName, items（使用項目舉例原文）, load（公斤／平方公尺）}；表後各項（車庫、走廊樓梯、屋頂露臺、人群聚集場所）在 notes。
- change-of-use-principles：建築物使用類組及變更使用辦法附表三變更使用原則表。rows {from 原類組, to 變更類組, value ☆○◎※△}，legend 是摘要，說明全文在 notes。
- change-of-use-review-items：同辦法附表四。rows {group 變更後類組, no 項次, item 規定項目, standard 檢討標準原文}；每類組 20 項，H-1、H-2 為 22 項。
- change-of-use-subordinate：同辦法附表五主從用途關係表。rows {subordinate 從屬用途, main 主用途, value ○△╳}。
- taoyuan-urban-zoning-coverage／taoyuan-public-facility-coverage：都市計畫法桃園市施行細則附表一（第 35 條，土地使用分區）與第四十四條附表二（公共設施用地）的建蔽率、容積率。每分區一列：zone、coverageText／floorAreaText（原文）、coverage／floorArea（上限 %，原文有但書或另訂時為 null）、coverageBase／floorAreaBase（「百分之 N，但…」的 N）、coverageByUse／floorAreaByUse（依用途分列，如停車場平面／立體、學校國中以下／高中（職）／大專以上）。都市計畫書或土管要點另有較嚴格規定者從其規定。
- nonurban-permitted-uses：非都市土地使用管制規則附表一。一個細目一列：landuseNo、landuse、item（容許使用項目）、free（免經申請許可使用細目）、permit（需經許可使用細目）、condition（附帶條件原文）、sameAs（原表寫「同○○用地」時照錄）、pages（原檔頁碼）。
- taoyuan-urban-zoning-coverage／taoyuan-public-facility-coverage 另有 history：106 年 6 月 16 日至 108 年 1 月 18 日的舊版附表（官方歷史法規頁的附件、sha256、與現行的差異）。附表一自 106 年起未變；附表二舊版沒有體育場用地。
- use-groups：建築物使用類組及變更使用辦法附表一。每組別一列：category、categoryName、categoryDefinition、group（A-1…I）、definition。
- use-group-examples：同辦法附表二（使用項目舉例）。每項一列：group、no、item（原文）、condition（「樓地板面積在五百平方公尺以上之下列場所」等前提，沒有時為 null）、places（依頓號拆開的場所名稱，括號說明照錄）。表列只是舉例。
- taoyuan-zoning-uses：都市計畫法桃園市施行細則各使用分區的使用限制。每條一列：zone、article、mode（banned 不得為下列使用、allowedOnly 以下列使用為限、approval 經核准得為下列使用、prohibitedActs 禁止行為、allowed 得為下列使用）、intro（前言原文）、以 mode 為名的款目清單 [{ref, text, subs}]、exception（前言但書）、moreParagraphs（第二項以下原文）、conditional [{item, condition, article}]（各款目但書與另條例外，如第十五條大型商場及飲食店）。
- fire-place-classes：各類場所消防安全設備設置標準第十二條。每目一列：class（甲、乙、丙、丁、戊類）、ref（第十二條第N款第M目）、item、places。
- fire-equipment-places：同標準第十四條至第三十條之一，應設置各種消防安全設備的場所。每條一列：equipment、article、intro、places [{ref, text, subs, classes}]、conditional、moreParagraphs；classes 是該款引用的第十二條類別與目（如「甲類第6目」），自動擷取，以原文為準。第十八條為表格，未收。
多條文的表在 source.articles 列出其他來源條文與 sha256，任一條文變動都會標 stale。
每張表的 source 記取材的條文或附件（kind、article 或 title／url）與當時原文的 sha256；表格在附件時另記 source.table。建置時比對現行條文或附件的 sha256，不符就在發布的檔與 manifest 標 stale: true、sourceCheck 列出比對結果：表示原文已變、整理可能過時，請改讀官方原文並更新整理。

## 土管要點整編（桃園市）
public/data/landuse.json 收的是每一次公告，本身不判斷哪份現行。整編把一個計畫單位（一個細部計畫或主要計畫的土地使用分區管制要點）整理成現行版：data/landuse-units/<id>.json 是人工設定（以哪份完整公告為底、前一版是哪份、其他公告和它的關係、OCR 修正、數字表、待確認），scripts/build-landuse-units.py 從 landuse.json 的頁面文字切點、套設定，寫到 public/data/landuse-units/<id>.json 與 index.json。單元清單見 public/data/landuse-units/index.json。
- base：底稿公告 {id, date, docNo, title, url, sourceSha256}；points：每一點 {no, chapter, text, pages, source, ocr, ocrChecked, corrections, changedInBase, previous, replaces, table}。text 取自原檔文字層，不重打；OCR 頁的點 ocrChecked=true 表示已逐字對照原檔圖面；ocrNumbersChecked=true 表示其中的數字（建蔽率、容積率、距離、面積、數量）已對照原檔圖面，文字沒有逐字核對（設定檔 base.ocrNumbersChecked 列點號）。omittedPages：該點跨過、但內容不在 text 裡的頁，要開原檔看——有文字層的點遇到掃描的圖面頁（OCR 大多不是整行文字），圖面的 OCR 不收；設定檔 cuts 截掉附圖或附錄時用 pages 指定剩下的頁。changedInBase=true 是這次公告與前一版（previous.source）比對有改的點，previous.text 是前一版文字，沒有 previous 表示新增。table 標示該點含表格（文字層排版會打散，數字以 zones 為準）。
- zones：{zone, coverage, floorArea（上限 %）, coverageByUse, rule, point, publicFacility, sameAs}；setbacks：{condition, distance（公尺）, rule, point}；overlays：增額容積、容積調派、最小開發規模等疊加規定；related：同計畫區其他公告與關係（沿革、已併入、前一版、主要計畫另有規定、另有細部計畫）；needsReview：整理時發現要再確認的地方（如主要計畫與細部計畫數字不一致、附圖範圍）。supersededBy：整個計畫區已併入另一個計畫、由另一個整編的條文管制時，填那個整編的 id（例如 yangmei-ic → yangmei-detail），本整編只當沿革；index 也帶這個欄位。含表格的點（tables）比對前後版時把字當成一袋：數字相同、一版的字都在另一版裡、多出的只是重複出現的字（表頭重複），算沒有修改；少了或多了一個詞仍算修改。
- public/data/landuse-units/areas.json：每個計畫區的整編涵蓋情形 {units, documents, claimed, pending:[{id, date, title, reason}]}；pending 是還沒有整編單元交代的公告與原因（文字層亂碼、對照表格式、早期掃描 OCR 品質不足、沒有土管條文、尚未整編）。人工判定的原因寫在 data/landuse-units-pending.json。
- OCR 頁的點沒有逐字核對時 ocrChecked 為空，從這些點擷取的數字在 zones 標 ocr: true，引用前請開原檔；index 的 ocrUnchecked 是這類點數，ocrNumbersUnchecked 是數字也還沒核對的點數。「(一)」點號最多縮排六個空白（有的文字層把「(十一)」縮得比「(十)」深）。base.style 標示點號格式（cn「一、」、cn-wide 縮排較深的「一、」、paren「(一)」、arabic「1.」、di 只認「第N點」）。
- manifest.landuseUnits（scripts/landuse-units.mjs）列出每個單元的 url、sha256、base、ocrUnchecked、stale、baseChanged、newerDocs，以及 areas（每區的單元與待整編公告數）。每次建置比對目前的 landuse.json：底稿公告文字變了（baseChanged），或整編建置之後 landuse.json 新增了同計畫區、日期比底稿新的公告（newerDocs；areas.json 的 seen 記錄建置當時已看過的公告），就標 stale: true——表示整編可能過時，請先讀較新的公告。只在 public/data/manifest.json，不進 App 內建 manifest 與離線包。
- 對照表格式的公告（只有「原條文／修正條文／說明」對照表）：scripts/extract-landuse-column.py 從原檔 PDF（sha256 須與 landuse.json 相同）讀出修正後那一欄，寫到 data/landuse-units/columns/<id>.json {id, sha256, column, fill, label, pages:[{n, ocr, box, text, keptFromOriginal}]}。有文字層的頁依表格線切欄讀文字；掃描頁依表格線逐格切圖交 PaddleOCR。加 --fill 時逐格讀，修正欄寫「維持原條文」的格子改取同列原條文欄（keptFromOriginal 記筆數）；同一點跨列或跨頁、只在第一格寫「維持原條文」時，之後修正欄空白的列也取原條文欄，直到出現新的點號或修正文字，寫「刪除」與表頭列不收。設定裡 base.column: true 就用這個檔切點；previous.column 可指定另一個檔（例如較新對照表的「原條文」欄當前一版）；previous.map {新點號: 舊點號或 null} 指定對照表上的對應，避免把新增的點誤配到文字相近的舊點。base.style 另有 da（「壹、貳、」）。
- 計畫書當底稿：有些公告市府只放都市計畫書（PF000002）、沒有土管要點檔，landuse.json 收不到。scripts/extract-plan-book-pages.py 把計畫書裡的土管要點頁存成 data/landuse-units/books/<書號>.json（格式同 landuse.json 的一筆，另有 source: plan-book、pageRange），build-landuse-units.py 把它當成一般公告，可做 base、previous、amendments 或 related；計畫書裡是對照表的，同樣用 scripts/extract-landuse-column.py 讀「變更後條文」欄（例如大溪埔頂 111 年社福用地案）；文字層編碼錯亂（多半不是中文字）的頁會自動改用 OCR（例如小烏來 111 年第一階段）；整編的 base 會標 planBook: true 與 pageRange。laterPlans：之後的計畫書已人工比對過土管要點的，記 {book, date, docNo, title, url, pages, sameAsBase, note}（例如高鐵特定區 115 年第二次通盤檢討，土管與底稿相同）。
- amendments：之後的部分修訂 [{id, points:[{no, text, pages}]}]，取代或新增該點（point 的 source 是修訂公告、replaces 是被取代的版本）。
- 整編只是方便閱讀：個案仍以原公告書圖與主管機關認定為準；基地屬於哪個細部計畫要查都市計畫圖或土地使用分區證明。

## 都委會會議紀錄（桃園市）
桃園市（含改制前桃園縣）都市計畫委員會的會議紀錄，取自都發局「委員會會議紀錄」（urdb.tycg.gov.tw/News.aspx?n=10720&sms=14376），每次會議一個 PDF（發文函、紀錄、附表）。scripts/sync-ucm.py 寫成 public/data/ucm/index.json 與 public/data/ucm/<s>.json（s 是都發局網頁的參數），每週同步只抓新會議。
- index.json：{source, sourceUrl, note, fetchedAt, stats:{meetings, pages, scanPages, cases}, failures, meetings:[{id, title, era（桃園市／桃園縣）, term（縣時期的屆）, no（次）, date（民國 yyy-mm-dd）, docNo（發文字號）, chair, posted, url（都發局網頁）, file（PDF）, sha256, bytes, pages, scanPages, ocrPages, cases}]}。
- cases：[{seq（會議內流水號；原檔編號偶有重複，以 seq 為準）, kind（報告／討論／臨時動議）, no, title（案由）, pages:[起, 迄], decision（決議或決定；附表、陳情綜理表與下一節不收，超過 3000 字截斷）}]。拆法依格式：市府時期每頁頁首有「討論事項第 1 案」；縣時期較早的沒有頁首，從後面接「說明」的「第１案：」判斷；更早的決議直接寫在前面摘要，從摘要取。
- <s>.json：{id, title, pages:[{n, text, scan?}]}。文字取自 PDF 文字層（相容漢字轉回一般碼位，行首縮排與欄位空白壓縮，換行保留）；幾乎沒有文字的頁（計畫圖、照片、掃描頁）標 scan: true、不放文字。桃園縣第 9～14 屆約 110 份是整份掃描檔，目前只有會議資料、沒有文字與案件。
- 對應土管公告：index.landuse 是 {土管公告 id（public/data/landuse.json）: [{meeting, date, era, term, no, kind, case, seq, match, score, latest?}]}，各案也有 landuse: [{id, match}]。比對案由「」裡的計畫名稱與公告名稱：match「same」是名稱相同（只差錯字、括號、全半形，相似度 ≥ 0.9，會議在公告前 8 年內）；「likely」是同一計畫區（名稱開頭的地名＋緊接的地區括號相同）、名稱相近（字元雙字組相似度 ≥ 0.57，公告前 3 年內），用在審議後改名才公告的案子。同一案審過多次全部列出，最接近公告日的標 latest。撤銷、撤回的議案不算。內政部都委會審的主要計畫不在市都委會，對不到是正常的。
- manifest.ucm 列出 index 與各會議檔的網址、sha256、bytes，只在 public manifest，不進 App 內建 manifest 與離線包。
- 決議多針對個案；個案的都市計畫內容以公告實施的計畫書圖為準，涉及主要計畫者以內政部都委會決議為準。

## 都委會審議原則（桃園市）
桃園市都市計畫委員會訂的審議原則不在桃園市法規網，而是公告在都發局都市計畫科「法規」頁（urdb.tycg.gov.tw/News.aspx?n=10783&sms=14381）的 PDF。scripts/import-tycg-urban-rules.py 讀 data/formal-sources/tycg-urban/<頁面 s 參數>.pdf（臺灣網路下載後原檔保存，sha256 記在 provenance），寫成 data/tycg-urban-rules-laws.json，併入 laws.json 與目錄，每週同步照原樣保留（sync-laws.py 的獨立來源清單）。
- id 為 桃園市-urdb-<s>，kind「地方規定」，url 是都發局公告頁，attachments 第一個是原檔 PDF（附件全文另有逐頁文字）。
- 收錄：土地變更負擔回饋審議原則（112.12.25 第 85 次）、宗教專用區檢討變更審議原則（114.10.21 修正）、工業區變更規範、工業區變更為醫療專用區回饋原則（106.6.2 第 15 次）、案件審議事項處理原則（114.03.28 第 94 次）。
- 文字取自 PDF 文字層（相容漢字轉回一般碼位），依「一、」分點，款目另起一行；表格（回饋比例表、目的事業主管機關表、案件審議事項處理原則表 1、表 2）依原檔逐列整理成「A → B：比例」等一行一列，並逐格比對原檔文字。流程圖與附圖不轉文字。
- 這些是都委會的審議原則，不是法規命令；個案回饋比例與方式以都市計畫書、都委會決議為準。都發局網站拒絕國外連線，有新版時要從臺灣下載原檔、更新 import 程式的頁面參數後重跑。

## 都市設計準則（桃園市）
都市設計準則（或都市設計管制要點、管制準則）寫在各案的都市計畫書（urplanning.tycg.gov.tw 的 PF000002 檔），不在土管要點檔裡。data/urban-design/<id>.json 是人工設定：哪一份計畫書（book、sha256）、第幾頁到第幾頁（pages）、名稱（name）、原書標題（heading）、適用範圍（scope）、對應的土管整編單元（units）、取代哪一筆（supersedes）。scripts/sync-urban-design.py 下載該計畫書、核對 sha256（市府換檔就停下，要重看頁碼），逐頁取文字層，沒有文字層的頁用 PaddleOCR（ocr: true，圖面頁只留圖說並標 figure: true，空白頁不收），寫到 public/data/urban-design/<id>.json 與 index.json。
- 每筆：{id, area, name, heading, scope, note, units, supersedes, plan:{caseId, area, title, kind, type, docNo, date, book, url, sha256}, pages:[{n（計畫書 PDF 頁碼）, text, ocr, figure}], ocrChecked, corrections}。
- 都市設計準則設定檔的 endBefore：章節在最後一頁中段結束時，從這段文字起的下一節不收（例如林口工五第 39 頁的「五、回饋計畫」）。
- manifest.urbanDesign（scripts/urban-design.mjs）列出每筆的 url、sha256、計畫、頁碼、units、ocrPages，被較新一筆取代的標 supersededBy。只在 public/data/manifest.json，不進 App 內建 manifest 與離線包。
- 本庫不判斷哪份是現行版本；同一計畫區之後可能有新的計畫書。掃描的計畫書（約一半）沒有文字層，還沒逐份 OCR，收錄以有文字層、能定位章節的為主。
- 找章節的工具：scripts/scan-plan-books.py 與 .github/workflows/plan-books.yml 讀全部計畫書的文字層（只放 artifact，不 commit）。掃描版計畫書另用 --ocr data/plan-book-scans.json（{書號: 掃描或字型錯亂的頁}）以 Tesseract 粗讀，只用來找標題；比對標題前先做 NFKC（文字層常用相容字元，「都」「市」等字不是一般碼位）。

## 法規附件全文
scripts/sync-attachments.py 下載每部法規列出的官方附件（附表、附件、圖例、書表、總說明），轉成逐頁文字，寫到 public/data/attachments/<法規 ID>.json（網址 /data/attachments/<URL 編碼的檔名>），總表 index.json。manifest.attachments 列出每部法規附件檔的 url、sha256、附件數、有文字的附件數、缺檔數、OCR 頁數、人工整理數；只在 public/data/manifest.json，不進 App 內建 manifest 與離線包。

每個附件：title、url（官方原檔）、kind（pdf、doc、docx、odf、xls、xlsx、image、page＝連到的是網頁而非檔案、missing＝抓不到）、sha256、bytes、retrieved、pages[{page, method, text}]。method＝text 是檔案文字層，ocr 是光學辨識，engine 記用哪個引擎（paddle＝PaddleOCR PP-OCRv6，同一行的方框以「 | 」相連；tesseract＝PaddleOCR 無法使用時的備援），可能有誤字，圖面類頁面辨識結果多半零碎；ODT／DOC 等先由 LibreOffice 轉 PDF 再取文字，保留頁碼與表格排版。表格只保留排版文字，格線不見；data/attachment-transcriptions/<法規 ID>.json 可對個別附件加人工對照原檔整理的 transcription（例如使用類組矩陣逐格寫成「原類組 → 變更類組：符號（條件）」），與擷取文字並列，不取代。以官方原檔為準。

臺北市（LawFileList）與新北市（FLAWDAT01）的法規連到的是附件清單頁而不是檔案：同步時會讀清單頁，改列出其中的每個檔案（同一個 index，listedOn 記清單頁網址）；清單頁抓不到時用上次的副本。

人工整理（transcription）：data/attachment-transcriptions/<法規 ID>.json 以附件標題為鍵，同步時併入該附件的 transcription。共同欄位：kind、method（整理方式與日期）、note、text（逐行文字，可直接閱讀與搜尋）、rows（結構化資料）、notes（原表說明與整理註記）。kind 有三種：
- use-group matrix（原類組 × 變更類組的矩陣，例如臺北市、基隆市、新竹市、連江縣、金門縣、桃園市）：rows 每格一列 {from 原類組, to 變更類組, value 原表符號}；同類組的空白格不列；一格兩個條件以「／」分隔；原表空白而非同類組者寫「（空白）」。legend {符號: 原表說明}，orientation 記原表的列與欄。金門縣以字後的組合底線（U+0332）表示原表加底線的 3、5。
- use-group list（依變更後類組列條件，例如臺中市、嘉義縣、澎湖縣、新竹縣）：fields 說明各欄；to 為變更後類組（新竹縣另有 from 原類組）。
- zone-use list（依土地使用分區列使用項目與規模，例如新北市、高雄市）：zone 分區，group／from 類組，items／fromItems 使用項目，scale／condition 規模或條件全文。
index.json 每部法規的 transcriptions 列出有整理的附件（attachment 序號、title、kind、rows 數）。搜尋合併檔也收整理文字：method＝transcription 的列，page 為 null，依行切成不超過 4000 字的 part／parts。
臺南市、宜蘭縣、南投縣、嘉義市、臺東縣、彰化縣的免辦變更使用規模寫在條文本身，沒有附表；花蓮縣辦法提到附表，但官方附件只有書表格式，本庫未收到該附表。整理只是方便查詢，以官方原檔為準。

附件標籤（labels）：條文以「附表一」「附件二」稱呼附件，但檔名不一定相同（都市計畫法桃園市施行細則第 35 條的附表一，官方檔名是「附件一.pdf」）。附件的 labels 收檔名裡的標籤，以及第一頁開頭一、二行的標題（如「附表一 土地使用分區建蔽率及容積率規定表」、「第四十四條附表二」）；內文中的「依附表一」不算。index.json 每部法規的 labels 是 {標籤: [附件序號]}，條文提到附表幾時用它找檔案。

搜尋用合併檔：public/data/attachments/search/all.json（全部）與 search/<地區>.json，manifest.attachments.search 列出網址。每頁一列 {law, name, attachment（該法規附件檔的第幾個附件）, title, page, method, engine, text, truncated}；text 把連續空白併成一個，超過 4000 字截斷並標 truncated，完整內容回該法規的附件檔讀。

部分縣市法規網拒絕國外連線（GitHub 上的每週同步連不到）：可用臺灣網路的瀏覽器把頁面與附件存成 {url: base64} 包，再用 scripts/import-local-pages.py（法規頁，交給 sync-laws.py --add-only --only-laws 解析）與 sync-attachments.py --import（附件）匯入。抓不到時保留上次擷取的內容。

## 最近變更與各地同步狀態
manifest.recentChanges：最近 90 天內本庫觀測到有變動的法規，依版本封存（data/history.json、data/versions）比對每部法規最新兩次封存，[{id, name, region, modified（現行修正日期）, recordedAt（本庫觀測時間，不是官方日期）, kinds, changedArticles}]。kinds：條文修正（條文與修正日期都變）、條文差異（修正日期未變，多為官方勘誤或本庫重新解析）、註記移除／註記新增（如「函告…無效」註記）、附件更新、修正日期、名稱；只有空白差異的不列。manifest.regionSync：各地區法規數、最近與最久一次向官方核對的時間（newestRetrieved、oldestRetrieved）、最近一次每週同步連不到或需人工確認的筆數（failedLastWeeklyRun），以及該次同步時間 lastWeeklyRun；有失敗的地區另有 refreshedSinceRun（之後已從臺灣補抓核對，retrieved 晚於該次同步）、notRefreshed（仍未核對、且仍在本庫的筆數）與 failureReason（仍未核對的法規中的一則原因；全部補抓後不列）。每週同步在 GitHub（國外）執行，拒絕國外連線的縣市網站一定失敗，要看 notRefreshed 判斷資料是否過時。連線失敗的原因會附上逐位址的 TCP 結果（如「IPv4 …: timed out」），手動檢查可跑 .github/workflows/probe.yml 或 scripts/probe-hosts.py。兩者都只在 public manifest。

## 查找與離線
索引只儲存文件位置與 CJK 字元、雙字的 delta-varint/base64 posting lists，沒有再次複製整段原文。候選交集後才載入對應法規／函釋，並用精確條號、別名、全部關鍵字及原文再驗證。

manifest.packs 描述中央、22 縣市和函釋包。首次只快取介面，選包採完整性校驗與成功後寫入收據；更新失敗保留舊版本。介面、資料、收據分開存放。瀏覽器清理空間可能使資料不完整，UI 必須如實標示。

## 共用別名
data/aliases.json 是唯一人工維護的別名來源；build 產生 /data/aliases.json 及 /data/yinxian-laws.js（named exports: aliases、laws）。其他工具可接入，不必另維護一份法規名稱／網址對照。

## 引用連結與靜態頁
`lib/citations.ts` 使用目錄正式名稱、條號與已解析的結構建立連結。`data/runtime-citations.json` 由 build 生成，只包含已知條號與連續項款數，不另維護一份條文原文。它是介面內部產物，不是穩定對外 API。

法規原文可辨識本法／本條例及保守的「依第○條」；函釋不從目前開啟的法規推測「本法」「同法」指誰。未指明項卻直接引用款時，不推測其母項。函釋引用連至本庫快照，不代表發文當時版本。

v0.18 build 產生 1,013 個 `/laws/<id>.html` 與靜態目錄 `/laws/index.html`。法規頁包含原文 HTML、結構錨點及同一份 JSON 快照；啟動互動介面時重用當頁 JSON。網站根目錄也提供可爬取的法規目錄。sitemap 共 1,015 個網址；不補造逐條修正日期或 sitemap lastmod。

Service Worker 管理下的已知法規網址由已驗證介面開啟，再讀取相應資料；初次不預存所有法規 HTML。未收錄的 law ID 不套用介面回退。單檔 HTML 的內部導航沿用 hash，分享時使用網站獨立網址。

## 官方圖文文件（v0.12）

`Law.document` 保存官方 PDF 的來源、來源頁、頁數、SHA-256、擷取日及版本說明。PDF 與逐頁抽取文字由 `data/documents/catalog.json` 管理；`manifest.documents[lawId]` 指向按需下載的內容定址分片（原始 PDF base64 + 頁面搜尋文字）。PDF 原始位元組保留，不重繪尺寸圖。`coverage: link` 仍表示尚無結構化全文，UI 另顯示「圖文 PDF」；不能用文字抽取代替官方圖表。PDF 日期獨立於 MOI 索引修正日期，重新抓取 HTML 不等於更新 PDF。


每週同步遇到以原文文件收錄、且文件取自該法規頁本身的法規（沒有專用解析器者），不再切條文，而是核對官方頁面與收錄的文件是否相同：HTML 文件比對正文（去除空白），PDF 文件比對頁面附件是否仍是同一個檔案連結。相同就更新擷取時間（status「已核對官方頁面（內容與收錄的原文文件相同）」）；不同則保留舊資料並回報「需重新收錄文件」。

## 原文文件與全站文件搜尋（2026-09-29）

`Law.document` 表示獨立原文文件，`format` 為 `pdf` 或 `html`（未提供時沿用PDF）。`coverage=full`仍只表示已拆分條文；`coverage=link`且具有`document`時已收錄原文文件，不等於僅有連結。僅來源連結必須同時沒有`document`。

- `manifest.documents[id]`：按需載入的原文文件。PDF包含原檔base64與逐頁抽取文字；HTML包含白名單清理後的正文HTML與完整文字，保留表格合併，不保留腳本、事件及站台樣式。
- `manifest.documentTexts[id]`：供搜尋驗證的文字資料`{pages:[{page,text}]}`，不含原檔PDF。索引列以`documentPage`標記實際頁碼，不借用`Article.no`。
- 公報合輯可提供`searchPages`限制搜尋正文；完整`pages`與原始PDF仍保留。`data/documents/catalog.json`的`searchRange`記錄頁碼及首尾原文界線，`startPage`設定預設閱讀頁。
- 文件結果使用`SearchHit.type=documents`與`documentPage`；全站「條文／文件」結果包含條文及文件頁。
- 網站分享路由為`/laws/<id>.html#document-page-N`；單檔版為`#law=<id>&page=N`。頁碼必須為正整數，閱讀器再依檔案頁數限制。
- Runtime目錄不再附帶完整附件清單、前言及備註；開啟法規時自內容資料取得，減少初始下載量。
- `python scripts/validate-documents.py`核對原檔、HTML文字及表格、PDF抽取文字與公報搜尋範圍。Python檢查需安裝requirements.txt。


## v0.15 版本、案件與實務來源

- `data/history.json.archive` 是完整封存的提交索引；`data/versions/objects/<sha256>.json` 保存正文與來源描述，`assets/<sha256>.<ext>` 保存原始檔及既有可讀文字。內容定址檔案不可覆寫；歷史雜湊不會被推定成不存在的歷史全文。`recordedAt` 為封存時間、`sourceRetrieved` 為資料來源擷取欄位，與官方修正／施行日期分開。
- v0.15 的 `data/practice/ntpc-interior-forms.json` 曾記錄官方原始清單與 11 份書表；`sourcePageSHA256` / `sha256` 各自驗證來源頁與原始 ODT，`versionLabel` 是官方清單標示。v0.17.1 停止生成 runtime 目錄、manifest 分片與離線包內容；v0.18 將該來源與相關匯入腳本移至專案外封存。既有案件的 source 引用仍可解析與匯出，停止提供目前收錄版本比對。
- `openlawtw-casebook` JSON schemaVersion 1：案件 folders 包含 name、notes、questions、entries。引用保存 locator、quote、contentHash、sourceHash、sourceURL、sourcePageURL、region、observedAt、officialModifiedAt、effectiveAt、capturedAt、note。匯入限制大小、驗證雜湊及安全網址，保存快照不會自動替換。


## v0.16 圖文章節衍生資料

`data/documents/readers/catalog.json` 對應 law ID 與圖文來源 JSON。每份 `reader.json` 保存官方原檔 SHA-256、章節／小節、原始逐行文字、跨頁段落與圖檔來源座標；圖檔用 SHA-256 驗證。衍生資料不改變原始 PDF、Law.article、coverage 或官方修正日期。

`manifest.documentReaders[id]` 指向不含圖片的章節目錄，保存章節、小節、搜尋文字、段落定位及各章 DataFile。各章分片按需載入，圖片以 base64 保留無損 WebP；所有分片均列入 manifest.files、所屬地區離線包與單檔 HTML。錯誤或版本不符可重試，並可切回官方原始 PDF。

既有 `#document-page-N` 仍是物理頁碼定位，圖文模式以章節和段落的來源頁碼開啟相應內容。一般法規章節只是 Article.path 的視圖分組，不改寫條文或項款。

## v0.18 新增來源與清理

`data/law-expansion-2026-09-29.json` 記錄本批新增 29 部法規與官方來源。`sync-laws.py --add-only --add-central` 僅匯入設定中缺少的中央法規；新增法規使用各自 `provenance.sources[id]` 的 `bulkKey`、XML SHA-256、來源批次及擷取時間，既有中央批次不被覆蓋。完整同步會清理個別中央來源紀錄，改用本次全量 CF／CM。

`validate-data.py --cache <目錄> --source-ids <逗號分隔ID>` 限定官方來源比對範圍，核心法規／函釋一致性仍全量檢查。`import-source-documents.py` 優先從文件目錄讀取已封存官方HTML，缺少才使用可指定的快取；`--queue` 接收經核實的待收錄來源清單。

已退役的實務資料包原始來源和匯入腳本於 v0.18 移到專案外備份；不影響既有案件引用資料格式。
