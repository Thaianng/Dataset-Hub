/** Small native SVG examples of the label a user is choosing. */
export default function TaskIllustration({ task }: { task: string }): JSX.Element {
  const detection = ["object-detection", "zero-shot-object-detection"].includes(task);
  const classification = ["image-classification", "zero-shot-image-classification", "video-classification"].includes(task);
  const scene = detection || classification || ["image-segmentation", "depth-estimation", "image-feature-extraction", "image-to-image", "image-text-to-text"].includes(task);
  const document = ["text-recognition", "text-detection", "key-information-extraction", "visual-question-answering", "visual-document-retrieval", "table-question-answering"].includes(task);
  return <svg viewBox="0 0 240 140" className={`task-illustration task-illustration-${task}`} aria-hidden="true" focusable="false">
    <rect width="240" height="140" rx="10" className="task-art-bg" />
    {scene && <>
      <rect x="16" y="14" width="208" height="112" rx="8" className="task-art-sky" />
      <circle cx="188" cy="36" r="12" className="task-art-sun" />
      <path d="M16 103L72 52L124 104L169 70L224 110V126H16Z" className="task-art-mountain" />
      <path d="M76 111V64L87 46L99 62H123L136 47L148 67V111Z" className="task-art-object" />
      <ellipse cx="112" cy="91" rx="32" ry="26" className="task-art-object" />
      <circle cx="100" cy="78" r="3" /><circle cx="124" cy="78" r="3" />
      <path d="M108 87L113 91L118 87M113 91V98" fill="none" stroke="currentColor" strokeWidth="2" />
    </>}
    {detection && <><rect x="72" y="41" width="81" height="77" rx="2" className="task-art-box" /><rect x="72" y="25" width="49" height="17" rx="3" className="task-art-accent" /><text x="80" y="37" className="task-art-on-accent">cat · 1</text><path d="M67 41H77M72 36V46M148 118H158M153 113V123" className="task-art-box" /></>}
    {classification && <><rect x="146" y="100" width="69" height="20" rx="10" className="task-art-accent" /><text x="157" y="114" className="task-art-on-accent">✓ cat</text>{task === "video-classification" && <path d="M27 22L27 43L43 33Z" className="task-art-accent" />}</>}
    {task === "image-segmentation" && <><path d="M77 110V65L87 47L99 62H123L136 48L147 67V110Z" className="task-art-mask" /><circle cx="77" cy="65" r="3" className="task-art-accent" /><circle cx="136" cy="48" r="3" className="task-art-accent" /><text x="166" y="119">mask</text></>}
    {task === "depth-estimation" && <><path d="M16 103L72 52L124 104L169 70L224 110V126H16Z" fill="var(--color-neutral)" opacity=".65" /><path d="M78 111V64L88 46L100 62H124L138 47L148 67V111Z" fill="var(--color-foreground)" opacity=".7" /><text x="24" y="32">near → far</text></>}
    {task === "image-feature-extraction" && <><rect x="161" y="59" width="55" height="58" rx="4" className="task-art-paper" />{[20, 38, 25, 45].map((height, i) => <rect key={i} x={168 + i * 11} y={109 - height} width="6" height={height} className="task-art-accent" />)}</>}
    {task === "image-to-image" && <><rect x="158" y="54" width="58" height="61" rx="6" className="task-art-paper" /><path d="M161 104L180 69L193 94L211 80" className="task-art-box" /><text x="163" y="121">target</text><path d="M139 76H157L152 71M157 76L152 81" className="task-art-box" /></>}
    {task === "image-text-to-text" && <><rect x="22" y="104" width="190" height="21" rx="4" className="task-art-paper" /><text x="32" y="119">A cat beside the window.</text></>}
    {document && <>
      <rect x="33" y="12" width="174" height="116" rx="5" className="task-art-paper" />
      <path d="M48 30H122M48 44H190M48 59H172M48 75H190M48 90H174M48 106H138" className="task-art-lines" />
      {task === "text-recognition" && <><rect x="42" y="45" width="157" height="51" rx="4" className="task-art-paper" /><text x="49" y="65" className="task-art-handwriting">Tiếng Việt có dấu</text><text x="49" y="86" className="task-art-handwriting">một dòng chữ...</text><rect x="102" y="108" width="94" height="16" rx="4" className="task-art-accent" /><text x="110" y="120" className="task-art-on-accent">text · toàn ảnh</text></>}
      {task === "text-detection" && <><rect x="43" y="34" width="155" height="19" className="task-art-box" /><rect x="43" y="64" width="155" height="19" className="task-art-box" /><text x="52" y="48">Vùng chữ thứ nhất</text><text x="52" y="78">Vùng chữ thứ hai</text></>}
      {task === "key-information-extraction" && <><rect x="41" y="47" width="158" height="50" rx="4" className="task-art-paper" /><text x="48" y="65">Tên → Nguyễn An</text><text x="48" y="84">Tổng → 150.000đ</text><rect x="41" y="47" width="158" height="50" rx="4" className="task-art-box" /></>}
      {task === "visual-question-answering" && <><rect x="43" y="49" width="153" height="48" rx="6" className="task-art-paper" /><text x="50" y="68">Q: Tổng tiền?</text><text x="50" y="86">A: 150.000đ</text></>}
      {task === "visual-document-retrieval" && <><rect x="18" y="101" width="201" height="24" rx="6" className="task-art-accent" /><text x="26" y="117" className="task-art-on-accent">query → tài liệu phù hợp ✓</text></>}
      {task === "table-question-answering" && <><rect x="43" y="41" width="152" height="54" className="task-art-paper" /><path d="M43 41H195V95H43ZM43 59H195M43 77H195M116 41V95" className="task-art-lines" /><text x="49" y="54">Tên</text><text x="124" y="54">Số lượng</text><text x="49" y="73">Bút</text><text x="125" y="73">3</text><text x="49" y="113">Có bao nhiêu? → 3</text></>}
    </>}
    {!scene && !document && <>
      <rect x="18" y="23" width="204" height="95" rx="7" className="task-art-paper" />
      {["translation", "text-to-text"].includes(task) ? <><text x="31" y="54">Xin chào</text><path d="M32 69H196L190 63M196 69L190 75" className="task-art-box" /><text x="126" y="99">Hello</text></> :
      task === "token-classification" ? <><text x="30" y="58">Nguyễn An ở Hà Nội</text><rect x="26" y="66" width="83" height="22" rx="4" className="task-art-accent" /><text x="38" y="81" className="task-art-on-accent">B-PER I-PER</text><text x="136" y="81">B-LOC I-LOC</text></> :
      task === "fill-mask" ? <><text x="30" y="54">Thủ đô là [MASK].</text><rect x="89" y="70" width="105" height="23" rx="4" className="task-art-accent" /><text x="108" y="86" className="task-art-on-accent">Hà Nội</text></> :
      ["text-classification", "zero-shot-classification"].includes(task) ? <><text x="30" y="55">Sản phẩm rất tốt!</text><rect x="94" y="72" width="109" height="24" rx="12" className="task-art-accent" /><text x="114" y="89" className="task-art-on-accent">positive ✓</text></> :
      task === "question-answering" ? <><text x="30" y="49">Hà Nội là thủ đô...</text><text x="30" y="72">Q: Thủ đô Việt Nam?</text><text x="30" y="97">A: Hà Nội</text></> :
      task === "summarization" ? <><path d="M31 40H196M31 52H175M31 64H191" className="task-art-lines" /><path d="M113 70V84L108 79M113 84L118 79" className="task-art-box" /><text x="31" y="105">Tóm tắt ngắn gọn.</text></> : <><text x="30" y="52">Prompt: Viết lời chào</text><path d="M31 66H190" className="task-art-lines" /><text x="30" y="96">Xin chào bạn! ▌</text></>}
    </>}
  </svg>;
}
