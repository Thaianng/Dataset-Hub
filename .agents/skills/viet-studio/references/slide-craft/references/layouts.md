# The twelve layouts

Read this when building or editing slides in a copy of `assets/deck.html`. Each entry gives the layout's job, its word budget for a presented deck in English (Vietnamese gets 1.5 times the words), the HTML to copy, and the ways it usually goes wrong.

## Contents

- The anatomy every content slide shares
- 1 Title
- 2 Section divider
- 3 Statement
- 4 Big number
- 5 Key figures
- 6 Chart
- 7 Comparison
- 8 Process or timeline
- 9 Image with caption
- 10 Quote
- 11 Table
- 12 Closing with the ask
- When no layout fits

## The anatomy every content slide shares

```html
<section class="slide slide--LAYOUT">
  <p class="kicker"><b>01</b>Section name</p>   <!-- row 1, y 88: where we are in the talk -->
  <h2>The claim this slide makes</h2>           <!-- row 2, y 140: one or two lines -->
  <div class="body"> ... </div>                 <!-- row 3, y 340 to 952 -->
  <aside class="notes">What the speaker says.</aside>
</section>
```

- The kicker repeats the name of the current section, with its number in `<b>`. It is the same text on every slide of that section.
- The footer (deck name, slide number) is drawn by the stylesheet from the `--footer` string on `<main class="deck">`. Do not type it into slides.
- `<em>` inside a title or a lead colours a few words with the accent. Use it on at most one phrase per slide, and on the phrase that is the point.
- `class="is-key"` marks the one column, step or cell that carries the message. One per slide.
- `data-step="1"`, `"2"` and so on make an element appear on the next key press. Steps with the same number appear together.
- Do not add `style` attributes for size, colour or position. If a slide seems to need one, its content is too long or it wants another layout.

## 1 Title

Job: say what this is, for whom and when. Budget: title 10 words, one line of description, three facts in the meta row.

```html
<section class="slide slide--title">
  <p class="kicker">Project · Occasion</p>
  <h1>Tổng kết quý III:<br>tăng trưởng, rủi ro và đề xuất</h1>
  <p class="lead">One line that says what the project is</p>
  <p class="meta"><span>Presenter, role</span><span>Meeting</span><span><time datetime="2026-10-08">08/10/2026</time></span></p>
  <aside class="notes">...</aside>
</section>
```

Goes wrong when: a logo wall, an agenda or a tagline is added; the title is a slogan and nobody can tell what the meeting is about; the line break falls in the middle of a phrase (place the `<br>` yourself after a colon or comma).

## 2 Section divider

Job: tell the room that a new part begins and what it will show. Budget: title 10 words, one optional line.

```html
<section class="slide slide--section">
  <p class="kicker"><b>02</b>Quý IV</p>
  <h2>Mở rộng được, nếu xử lý ba rủi ro trước</h2>
  <p class="lead">Rủi ro, lộ trình và việc cần duyệt</p>
  <aside class="notes">...</aside>
</section>
```

Goes wrong when: the title is the section's name alone ("Phần 2: Rủi ro"), which wastes a slide; dividers appear every two slides, so the dark ground stops meaning anything; a short deck (under 8 slides) has dividers at all.

## 3 Statement

Job: land one sentence, usually the takeaway or the root cause. Budget: 20 words, three lines at most, nothing else on the slide.

```html
<section class="slide slide--statement">
  <p class="kicker">Điều cần nhớ</p>
  <h2>Đặt lịch trực tuyến đã thành kênh chính. Giờ là lúc <em>mở rộng trước Tết</em>.</h2>
  <aside class="notes">...</aside>
</section>
```

Goes wrong when: it is used more than twice in a deck, so no sentence stands out; a sub-point is added underneath; the sentence is a vague value ("Chất lượng là trên hết") and not something this talk proves.

## 4 Big number

Job: make one number unforgettable. Budget: the number, one sentence of 20 words that says what it counts and against what, one source line.

```html
<section class="slide slide--number">
  <p class="kicker"><b>01</b>Kết quả</p>
  <h2>Hơn 6 trên 10 lượt hẹn nay được đặt trực tuyến</h2>
  <div class="body">
    <p class="num">62<small>%</small></p>
    <div>
      <p class="lead">lượt hẹn tháng 9 đến từ ứng dụng và Zalo, tăng từ 38% hồi tháng 6.</p>
      <p class="label">Nguồn: hệ thống đặt lịch, 8 phòng khám</p>
    </div>
  </div>
  <aside class="notes">...</aside>
</section>
```

The number holds up to four characters at this size ("62%", "1,2", "4×"); put the unit in `<small>`. A longer value ("38.300") belongs on the key-figures layout.

Goes wrong when: the number has no comparison, so nobody knows if it is good; the precision is false (62,4% from a sample of 80); two big-number slides sit next to each other; the title only repeats the number and adds no meaning.

## 5 Key figures

Job: report two or three measures at once. Budget: per figure, the value, 6 words of what it is, 4 words of comparison. Three figures at most.

```html
<section class="slide slide--figures">
  <p class="kicker"><b>01</b>Kết quả</p>
  <h2>Cả ba chỉ số chính đều vượt mục tiêu quý</h2>
  <div class="body">
    <ul class="figures">
      <li><span class="fig">38.300</span><span class="what">lượt hẹn trong quý</span><span class="label">Mục tiêu 35.000</span></li>
      <li><span class="fig">4,6<small>/ 5</small></span><span class="what">điểm hài lòng của bệnh nhân</span><span class="label">Mục tiêu 4,3</span></li>
      <li><span class="fig">9%</span><span class="what">lượt hẹn bị bỏ</span><span class="label">Mục tiêu dưới 12%</span></li>
    </ul>
  </div>
  <aside class="notes">...</aside>
</section>
```

Goes wrong when: there are four or more figures (that is a table, or two slides); the figures do not support the title's claim; each figure gets an icon or a coloured card, which adds ink and no information; units differ in style ("9%" beside "0.09").

## 6 Chart

Job: show a trend or a difference in data. Budget: the title states the finding; on the chart, direct labels only, about 12 short labels at most.

```html
<section class="slide slide--chart">
  <p class="kicker"><b>01</b>Kết quả</p>
  <h2>Lượt đặt trực tuyến tăng gấp đôi sau khi có nhắc lịch qua Zalo</h2>
  <div class="body">
    <svg class="plot" viewBox="0 0 1680 612" role="img" aria-labelledby="c1t c1d">
      <title id="c1t">What is plotted</title>
      <desc id="c1d">The finding in one sentence, with the numbers.</desc>
      <line class="axis" x1="60" x2="1380" y1="520" y2="520"/>
      <polyline class="mute" points="..."/>   <!-- context series, grey -->
      <polyline class="main" points="..."/>   <!-- the series the title is about, accent -->
      <text class="v-main" x="1416" y="64">8.600</text>
      <text class="s-main" x="1416" y="102">Trực tuyến</text>
    </svg>
  </div>
  <aside class="notes">...</aside>
</section>
```

The viewBox is the body area in slide pixels (1680 by 612), so a `font-size` of 24 in the chart is 24px on the slide. The sample in the template is a complete two-line chart with an event marker to copy from: one axis line, no gridlines, values written at the ends of the lines, the series named beside its last point.

Goes wrong when: the title names the data ("Lượt đặt theo tháng"); a legend sits in a corner and the eye has to travel; every series has its own colour; gridlines and tick labels outnumber the data points; the chart is a screenshot from a spreadsheet; text in the chart is under 24.

## 7 Comparison

Job: set two options or two states side by side. Budget: per column, a 6-word label, one figure or 3-word verdict, two lines of 6 words. The same rows in the same order on both sides.

```html
<section class="slide slide--compare">
  <p class="kicker"><b>01</b>Kết quả</p>
  <h2>Nhắc lịch tự động giảm gần một nửa số lượt bỏ hẹn</h2>
  <div class="body">
    <div class="compare">
      <div>
        <p class="label">Quý II · lễ tân gọi điện nhắc</p>
        <span class="fig">17%</span>
        <ul><li>Nhắc được 6 trên 10 bệnh nhân</li><li>Lễ tân mất 2 giờ mỗi ngày</li></ul>
      </div>
      <div class="is-key">
        <p class="label">Quý III · Zalo nhắc trước 24 giờ</p>
        <span class="fig">9%</span>
        <ul><li>Nhắc được mọi bệnh nhân có Zalo</li><li>Lễ tân còn 20 phút mỗi ngày</li></ul>
      </div>
    </div>
  </div>
  <aside class="notes">...</aside>
</section>
```

Goes wrong when: the two columns list different things, so nothing can be compared; neither side is marked as the point; there are three or more options (use a small table); each column is a paragraph.

## 8 Process or timeline

Job: show order, in time or in steps. Budget: three to five steps; per step a date or number, 5 words of what, 4 words of detail.

```html
<section class="slide slide--process">
  <p class="kicker"><b>02</b>Quý IV</p>
  <h2>Mười hai phòng khám mới lên hệ thống trong ba đợt</h2>
  <div class="body">
    <ol class="steps">
      <li><span class="when">Tháng 10</span><span class="what">4 phòng&nbsp;khám TP.HCM</span><span class="label">Nâng máy chủ</span></li>
      <li data-step="1"><span class="when">Tháng 11</span><span class="what">...</span><span class="label">...</span></li>
      <li data-step="2" class="is-key"><span class="when">15/01/2027</span><span class="what">...</span><span class="label">...</span></li>
    </ol>
  </div>
  <aside class="notes">...</aside>
</section>
```

Goes wrong when: there are six or more steps (group them into phases); the steps are not in order and only look like a process; every step is marked as key; arrows, chevrons and icons are added to a line that already shows direction; a build is used in a deck that will be sent, where the reader never presses a key.

## 9 Image with caption

Job: show the real thing: the product screen, the place, the object. Budget: title, one sentence of 15 words, one caption line saying what the picture is.

```html
<section class="slide slide--image">
  <p class="kicker"><b>01</b>Kết quả</p>
  <h2>Bệnh nhân đặt xong một lịch hẹn trong ba bước</h2>
  <div class="body">
    <p class="lead">Chọn bác sĩ, chọn giờ, xác nhận. Trung bình 48 giây.</p>
    <p class="label">Màn hình chọn giờ, bản 2.3</p>
  </div>
  <figure class="frame"><img src="screen.jpg" alt="Màn hình chọn giờ khám"></figure>
  <aside class="notes">...</aside>
</section>
```

The frame is the right 880 of 1920 pixels, full height, and the picture is cropped to fill it (`object-fit: cover`), so supply an image at least 880 by 1080 with its subject near the centre. Every image slide in the deck uses this frame. The template draws a phone screen in SVG as a stand-in; replace the whole `<svg>` with an `<img>`.

Goes wrong when: the picture is decoration (a handshake, a light bulb); the caption describes what everyone can see and not why it matters; a screenshot is shown whole and its text is unreadable (crop to the part the title is about); pictures on different slides have different frames, corners or shadows.

## 10 Quote

Job: bring in a customer's, user's or expert's own words. Budget: 25 words, a name and a role.

```html
<section class="slide slide--quote" data-title="Bệnh nhân quý nhất việc đặt được lịch ngoài giờ">
  <p class="kicker"><b>01</b>Kết quả</p>
  <blockquote>
    <p>“Tôi đặt lịch cho mẹ lúc mười một giờ đêm. Sáng hôm sau chỉ việc đưa bà đến.”</p>
    <footer><b>Chị Ngọc Anh</b>, bệnh nhân tại phòng khám Thủ Đức</footer>
  </blockquote>
  <aside class="notes">...</aside>
</section>
```

`data-title` holds the claim the quote supports. It is not drawn; it gives the slide a line in the ghost deck and in the lint.

Goes wrong when: the quote was written by the presenter (never invent one; leave the slide out); it runs over three lines; it praises in general terms ("Sản phẩm tuyệt vời") and proves nothing; there is no name, so it reads as made up.

## 11 Table

Job: give exact values people will look up or check. Budget: 5 rows by 4 columns, 6 words per cell.

```html
<section class="slide slide--table">
  <p class="kicker"><b>02</b>Quý IV</p>
  <h2>Mỗi rủi ro đã có người chịu trách nhiệm và hạn xử lý</h2>
  <div class="body">
    <table>
      <thead><tr><th scope="col">Rủi ro</th><th scope="col">Mức</th><th scope="col">Phụ trách</th><th scope="col">Hạn</th></tr></thead>
      <tbody>
        <tr><th scope="row">Máy chủ quá tải lúc 7 đến 9 giờ sáng</th><td class="is-key">Cao</td><td>Minh, hạ tầng</td><td>31/10</td></tr>
      </tbody>
    </table>
  </div>
  <aside class="notes">...</aside>
</section>
```

Goes wrong when: a spreadsheet is pasted in (pick the rows that matter and put the full table in an appendix or a document); the table shows a trend that a chart would show better; every cell is coloured; numbers are left-aligned with different decimals (give number cells and their column head `class="n"`, which aligns them right, and use the same precision down a column).

## 12 Closing with the ask

Job: ask for the decision, or state what happens next. Budget: title 10 words; three lines at most, each 6 words plus a number or date.

```html
<section class="slide slide--close">
  <p class="kicker">Đề nghị</p>
  <h2>Xin ban điều hành duyệt ba việc trong hôm nay</h2>
  <div class="body">
    <ol class="asks">
      <li><span>Ngân sách hạ tầng 1,2 tỷ đồng</span><span class="label">cho quý IV</span></li>
      <li><span>Hai nhân sự vận hành</span><span class="label">từ 01/11</span></li>
      <li><span>Danh sách 12 phòng khám</span><span class="label">chốt trước 20/10</span></li>
    </ol>
  </div>
  <aside class="notes">...</aside>
</section>
```

Goes wrong when: the slide says "Cảm ơn" or "Q&A"; the asks have no number, owner or date; there are five asks, so none is decided; the slide summarises the talk and asks for nothing.

## When no layout fits

- A list of points: first try to turn it into figures, a comparison, a timeline or a table. If it is truly a list of three or four parallel items, use the key-figures layout with a word in place of each figure, or the closing layout's rows.
- Code or a command: use the image layout with the code as a cropped, large screenshot, or show the one line that matters as a statement. A slide is a poor place to read code; put the full listing in a document.
- A diagram: use the chart layout and draw the diagram in the SVG, with at most 5 to 7 boxes, labels at 24 or larger, and the one path that matters in the accent.
- Two pictures: two image slides.
