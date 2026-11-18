# Report types: skeletons and filled outlines

Read this at step 2 of the workflow, for the one type being written. Each type lists its sections in order, the question each section must answer, a typical length, and an outline filled in Vietnamese. The outlines are invented examples of shape; never reuse their numbers.

## Contents

1. What every type shares
2. Status or progress report (báo cáo tiến độ)
3. Quarterly or project summary (báo cáo tổng kết)
4. Analysis or research report (báo cáo phân tích)
5. Proposal (đề xuất)
6. Options comparison with a recommendation
7. Post-mortem (báo cáo sự cố)
8. Technical report with data
9. When a request fits two types

## 1. What every type shares

| Part | Must answer | Limit |
| --- | --- | --- |
| Title | What is the finding or the ask? | One sentence, under about 14 words |
| Label line | What kind of document, which period, which team? | One line above the title |
| Meta | Who wrote it, for whom, when, which version? | Four short fields |
| Summary | If I read nothing else, what do I know and what do you want from me? | About 150 words or 5 lines |
| Next steps | Who does what by when? | A table: action, owner, date |
| Sources and notes | Where does each number come from, and which are estimates? | A numbered list |
| Appendix | How was it computed, and where is the raw data? | As long as needed, on its own page |

A summary has three moves: the answer, the two or three facts it rests on, the ask with its date. Write it last and place it first. If a section of the body adds nothing the summary needs, ask whether the section is needed.

Length is a ceiling, not a target. A status report that says everything in half a page is better than one padded to two.

## 2. Status or progress report (báo cáo tiến độ)

Reader: a manager or sponsor who wants to know whether they are needed. Length: 1 to 2 pages. Repeats on a schedule, so keep the same section order every time; the reader learns where to look.

| Section | Must answer |
| --- | --- |
| Overall state | On track, at risk or off track against the plan, and by how much? |
| Done since the last report | What was finished (not "worked on"), with a number where one exists? |
| Next period | What will be finished by the next report? |
| Risks and blockers | What could move the date or the cost, how likely, and what is being done? |
| Decisions needed | What do you need from the reader, by when? |

```
Nhãn:     Báo cáo tiến độ tuần 42, dự án chuyển kho dữ liệu
Tiêu đề:  Chuyển kho dữ liệu chậm một tuần vì thiếu quyền truy cập, vẫn kịp hạn 30/11
Tóm tắt:  14/20 bảng đã chuyển xong. Chậm một tuần so với kế hoạch do chờ cấp quyền
          cho hệ thống kế toán. Cần Phòng CNTT cấp quyền trước 24/10 để giữ hạn 30/11.
1  Tiến độ chung: chậm một tuần, còn hai tuần dự phòng
2  Đã xong trong tuần: chuyển 4 bảng bán hàng, đối chiếu khớp 100%
3  Tuần tới: chuyển 3 bảng kho và chạy thử báo cáo tồn
4  Rủi ro: quyền truy cập hệ thống kế toán chưa được cấp
5  Cần quyết định: Phòng CNTT cấp quyền trước 24/10
```

Do not list activity ("đã họp", "đang xem xét"). A status report lists results and dates.

## 3. Quarterly or project summary (báo cáo tổng kết)

Reader: leadership looking back on a period and deciding what to change. Length: 4 to 8 pages. The template in `assets/report.html` is this type.

| Section | Must answer |
| --- | --- |
| Results against targets | Did we hit the numbers we set, and which ones not? |
| What drove the results | Which two or three causes explain most of the change? |
| What went wrong | What is worse than last period, and is it a one-off or a trend? |
| Outlook | What happens next period if nothing changes? |
| Proposals | What do you recommend, with cost and expected effect? |
| Next steps | Who does what by when? |

```
Nhãn:     Tổng kết quý III/2026, Hạt Dẻ
Tiêu đề:  Doanh thu quý III tăng 14%, nhưng phí giao hàng đang làm mỏng biên lợi nhuận
Tóm tắt:  Doanh thu 18,4 tỷ đồng, +14%. Biên lợi nhuận gộp giảm 2,3 điểm, hơn một nửa
          do phí giao hàng. Đề nghị duyệt phương án gom tuyến trong cuộc họp 14/10.
1  Doanh thu tăng 14% nhờ khách cũ mua lại qua ứng dụng
2  Biên lợi nhuận gộp giảm 2,3 điểm, hơn một nửa do phí giao hàng
3  Trong hai phương án giảm phí, gom tuyến tiết kiệm hơn và làm được ngay
4  Việc cần làm trong quý IV
A  Phụ lục: cách tính và số liệu theo tháng
```

Compare every figure with something: the target, the previous period or the same period last year. A number alone tells the reader nothing about good or bad.

## 4. Analysis or research report (báo cáo phân tích)

Reader: someone who asked a question and will act on the answer; often a second reader who will check the method. Length: 5 to 15 pages.

| Section | Must answer |
| --- | --- |
| The question | What was asked, and what was left out of scope? (Two or three lines, can sit in the summary.) |
| Findings, most important first | What did you find? One section per finding, each with its evidence. |
| Limits | What can the data not show, and how sure are you? |
| Implications | So what should the reader do or expect? |
| Next steps | What further work or decision follows? |
| Appendix: method and data | How could someone repeat this? |

```
Nhãn:     Báo cáo phân tích, khách hàng rời bỏ gói Cơ bản, tháng 1 đến 9/2026
Tiêu đề:  Hai phần ba khách rời gói Cơ bản bỏ đi trong 30 ngày đầu, chủ yếu vì chưa cài xong
1  66% khách rời bỏ trong 30 ngày đầu, trước khi dùng tính năng chính
2  Khách hoàn tất cài đặt trong tuần đầu ở lại lâu gấp ba
3  Giá không phải lý do chính: chỉ 12% nêu giá khi huỷ
4  Giới hạn: khảo sát lý do huỷ chỉ có 31% khách trả lời
5  Đề xuất: hỗ trợ cài đặt trong 7 ngày đầu, đo lại sau một quý
A  Phụ lục: nguồn dữ liệu, định nghĩa "rời bỏ", cách tính
```

Order findings by importance to the decision, not by the order they were discovered. Put the method in the appendix unless the reader's first question is "how do you know".

## 5. Proposal (đề xuất)

Reader: someone who can say yes and will be asked to justify it. Length: 2 to 6 pages.

| Section | Must answer |
| --- | --- |
| Problem and its cost | What is wrong today, for whom, and what does it cost per month or per incident? |
| Proposed solution | What exactly will be done? |
| Cost, benefit, schedule | How much, what return, by when, and how will we know it worked? |
| Alternatives considered | What else was looked at, including doing nothing, and why not? |
| Risks | What could go wrong and what limits the damage? |
| Approval asked for | What exactly do you want approved: budget, people, a date? |

```
Nhãn:     Đề xuất, Phòng Chăm sóc khách hàng
Tiêu đề:  Đề xuất thêm 2 nhân viên ca tối để giảm thời gian chờ từ 14 xuống 5 phút
1  Ca tối nhận 38% cuộc gọi nhưng chỉ có 20% nhân sự
2  Thêm 2 nhân viên ca 18h đến 22h từ tháng 12
3  Chi phí 34 triệu đồng mỗi tháng, dự kiến giảm 40% cuộc gọi bị bỏ
4  Đã cân nhắc: chatbot (cần 4 tháng) và giữ nguyên (mất khoảng 60 đơn mỗi tháng)
5  Rủi ro: tuyển không kịp trước mùa cao điểm
6  Đề nghị duyệt ngân sách 102 triệu đồng cho quý IV
```

The "do nothing" option always appears, with its cost, because it is the real alternative the approver is weighing.

## 6. Options comparison with a recommendation

Reader: a decision maker choosing between two to four options. Length: 2 to 5 pages.

| Section | Must answer |
| --- | --- |
| Recommendation (in the title and summary) | Which option, and the one reason that decides it? |
| Criteria | What matters for this choice, in order of weight? |
| Options side by side | How does each option score on each criterion? One table, same rows for every option. |
| Why the recommended one | Which criteria decided it, and what does it give up? |
| What would change the recommendation | Under which condition is another option better? |
| Next steps | What happens after the choice? |

```
Tiêu đề:  Nên chọn PostgreSQL tự vận hành: rẻ hơn 40% và đội đã có kinh nghiệm
1  Ba tiêu chí quyết định: chi phí ba năm, công vận hành, thời gian chuyển đổi
2  So sánh ba phương án trên cùng tiêu chí
3  PostgreSQL thắng ở chi phí và kinh nghiệm, thua ở công vận hành
4  Nếu đội vận hành giảm dưới 2 người, dịch vụ quản lý sẽ hợp lý hơn
5  Việc cần làm sau khi chọn
```

Present the options fairly: each gets its strongest case. A comparison written to make one option look bad is noticed and discounted.

## 7. Post-mortem (báo cáo sự cố)

Reader: the team, managers and sometimes customers. Length: 2 to 5 pages. Blameless: it names systems and decisions, never a person at fault.

| Section | Must answer |
| --- | --- |
| Impact | Who was affected, how badly, for how long? In numbers. |
| Timeline | What happened when, with times in one time zone? A table. |
| Root cause | Why did it happen, and why was it not caught earlier? |
| What worked, what did not | Which defences held, which failed? |
| Actions | What prevents a repeat? Each with owner and date. |

```
Nhãn:     Báo cáo sự cố, 03/11/2026
Tiêu đề:  Thanh toán gián đoạn 47 phút do chứng chỉ hết hạn, 312 đơn bị ảnh hưởng
1  Ảnh hưởng: 312 đơn thất bại từ 09:12 đến 09:59, ước tính 118 triệu đồng
2  Diễn biến từ 09:12 đến 09:59
3  Nguyên nhân gốc: chứng chỉ gia hạn thủ công, lời nhắc gửi vào hộp thư đã ngừng dùng
4  Cảnh báo phát hiện sau 9 phút; quy trình khôi phục chạy đúng
5  Ba việc ngăn lặp lại, có người phụ trách và hạn
```

State the cause only when it is confirmed. Before that, write "chưa xác định, đang kiểm tra X" with the time of the next update.

## 8. Technical report with data

Reader: engineers or a technical lead; sometimes a manager who reads only page one. Length: 5 to 20 pages.

| Section | Must answer |
| --- | --- |
| Result against the question | What was measured or built, and what is the result in one number? |
| Method in brief | What was tested, on what, how many runs? Enough to trust the result; detail in the appendix. |
| Results | What do the data show? One section per result, each with a table or chart. |
| Limits | Where does the result not apply? What was not tested? |
| Recommendation | What should be done with this? |
| Appendix | Environment, versions, commands, raw results, so the test can be repeated. |

```
Tiêu đề:  Chuyển sang bộ nhớ đệm phân tán giảm thời gian phản hồi p95 từ 420 xuống 180 ms
1  Thời gian phản hồi p95 giảm 57% ở tải 500 yêu cầu mỗi giây
2  Cách đo: 5 lần chạy, mỗi lần 10 phút, trên môi trường giống sản xuất
3  Mức cải thiện giữ nguyên đến 800 yêu cầu mỗi giây, sau đó giảm dần
4  Chưa kiểm tra: hành vi khi một nút bộ nhớ đệm ngừng hoạt động
5  Đề xuất triển khai cho dịch vụ tìm kiếm trước, đo hai tuần
A  Phụ lục: cấu hình, lệnh chạy, kết quả từng lần
```

Give every measurement its unit, sample size and spread (range or percentile). A single run is an anecdote; say so if that is all there is.

## 9. When a request fits two types

- A summary that ends in a request for money: write the summary type and make the last body section a short proposal (problem, solution, cost, ask). The template does this.
- An analysis that compares options: lead with the recommendation as in type 6 and keep the findings as its evidence.
- A status report that grew past 2 pages: it has become a summary. Either cut it back or switch skeleton; a status report nobody finishes fails at its one job.
- "Báo cáo" with no further detail: ask what decision or question it serves. If no answer comes, default to the summary type and state the assumption.
