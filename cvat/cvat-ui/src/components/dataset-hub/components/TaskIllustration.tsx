import { formatMessage } from "i18n";
import objectDetection from "../../../assets/task-illustrations/object-detection.webp";
import imageClassification from "../../../assets/task-illustrations/image-classification.webp";
import imageSegmentation from "../../../assets/task-illustrations/image-segmentation.webp";
import depthEstimation from "../../../assets/task-illustrations/depth-estimation.webp";
import imageToImage from "../../../assets/task-illustrations/image-to-image.webp";
import videoClassification from "../../../assets/task-illustrations/video-classification.webp";
import imageFeatureExtraction from "../../../assets/task-illustrations/image-feature-extraction.webp";
import textRecognition from "../../../assets/task-illustrations/text-recognition.webp";
import textDetection from "../../../assets/task-illustrations/text-detection.webp";
import keyInformationExtraction from "../../../assets/task-illustrations/key-information-extraction.webp";
import imageTextToText from "../../../assets/task-illustrations/image-text-to-text.webp";
import visualQuestionAnswering from "../../../assets/task-illustrations/visual-question-answering.webp";
import visualDocumentRetrieval from "../../../assets/task-illustrations/visual-document-retrieval.webp";
import textClassification from "../../../assets/task-illustrations/text-classification.webp";
import tokenClassification from "../../../assets/task-illustrations/token-classification.webp";
import tableQuestionAnswering from "../../../assets/task-illustrations/table-question-answering.webp";
import questionAnswering from "../../../assets/task-illustrations/question-answering.webp";
import translation from "../../../assets/task-illustrations/translation.webp";
import summarization from "../../../assets/task-illustrations/summarization.webp";
import textGeneration from "../../../assets/task-illustrations/text-generation.webp";
import textToText from "../../../assets/task-illustrations/text-to-text.webp";
import fillMask from "../../../assets/task-illustrations/fill-mask.webp";

const TASK_ART: Readonly<Record<string, string>> = {
  "object-detection": objectDetection,
  "image-classification": imageClassification,
  "image-segmentation": imageSegmentation,
  "depth-estimation": depthEstimation,
  "image-to-image": imageToImage,
  "video-classification": videoClassification,
  "image-feature-extraction": imageFeatureExtraction,
  "text-recognition": textRecognition,
  "text-detection": textDetection,
  "key-information-extraction": keyInformationExtraction,
  "image-text-to-text": imageTextToText,
  "visual-question-answering": visualQuestionAnswering,
  "visual-document-retrieval": visualDocumentRetrieval,
  "text-classification": textClassification,
  "token-classification": tokenClassification,
  "table-question-answering": tableQuestionAnswering,
  "question-answering": questionAnswering,
  translation,
  summarization,
  "text-generation": textGeneration,
  "text-to-text": textToText,
  "fill-mask": fillMask,
  "zero-shot-object-detection": objectDetection,
  "zero-shot-image-classification": imageClassification,
  "zero-shot-classification": textClassification,
};

/** Decorative task examples shared by dataset creation and metadata editing. */
export default function TaskIllustration({ task }: { task: string }): JSX.Element {
  const src = TASK_ART[task];
  if (!src) throw new RangeError(formatMessage("No illustration configured for dataset task: {0}", [String(task)]));
  return <img className="task-illustration" src={src} alt="" aria-hidden="true"
    width={480} height={280} loading="lazy" decoding="async" />;
}
