# SiteGuard poster (A3): content

Fonts: headings Times New Roman 24 pt, text Times New Roman 20 pt.
Block diagram: `docs/poster/block_diagram.png` (3780 x 1884 px, 300 dpi, print quality).
All numbers below were measured; see `docs/AUDIT.md`.

---

## Header

RV INSTITUTE OF TECHNOLOGY AND MANAGEMENT®
Approved by AICTE, Affiliated to VTU Belagavi
Department of ____________________

## 1. Title

**SiteGuard: Real-Time AI Safety Monitoring for Construction Sites**

## 2. Team and guide

| Name | USN |
| --- | --- |
| Dheeraj ________ | ________ |
| Vedh ________ | ________ |
| Yashwanth ________ | ________ |
| Shashank ________ | ________ |
| Shantanu ________ | ________ |

Guide: ____________________, Designation, Department of ________, RV Institute of Technology and Management, Bengaluru

## 3. Abstract (98 words)

Construction is among the most hazardous occupations, and many accidents involve missing personal
protective equipment (PPE), entry into dangerous areas, or falls. SiteGuard is an offline
computer-vision system that watches CCTV or video feeds in real time. A YOLOv8 model fine-tuned on
2,599 site images detects workers, helmets and safety vests; BoT-SORT tracking gives each worker a
stable ID; MediaPipe Pose detects falls; and drawn polygons mark danger zones. Confirmed violations
trigger a siren, voice warnings in four Indian languages, a photo log and Telegram alerts, reviewed
in a web console. Helmet and vest detection reach 0.91 mAP50.

## 4. Introduction (93 words)

Safety officers cannot watch every worker at every moment, and manual CCTV monitoring is tiring and
error-prone. Many sites already have cameras, but the footage is usually reviewed only after an
accident. Automatic monitoring can turn these cameras into an early-warning system. The objectives
of SiteGuard are: (1) detect workers without a helmet or safety vest, (2) detect entry into marked
danger zones, (3) detect worker falls, (4) alert immediately on site and to the supervisor, and
(5) run fully offline on an ordinary laptop, so it is affordable and keeps video private.

## 5. Methodology / Approach

[Block diagram: block_diagram.png]

1. **Dataset and training**: Roboflow "Construction Safety" dataset (2,599 training images, 74 test
   images); YOLOv8n pre-trained on COCO, fine-tuned for 100 epochs at 640 px on a Kaggle T4 GPU.
   Classes used: Hardhat, NO-Hardhat, Safety Vest, NO-Safety Vest, Person.
2. **Stage 1, worker detection and tracking**: YOLOv8 finds workers in every 2nd frame; BoT-SORT with
   re-identification keeps the same ID when a worker is briefly hidden.
3. **Stage 2, PPE check**: each worker is cropped and enlarged, then checked for a helmet on the head
   and a vest on the body. Each frame gives wearing / not wearing / can't tell (too small, hidden,
   cut off).
4. **Danger zones**: the worker's feet point is tested against polygons drawn on the camera view.
5. **Fall detection**: MediaPipe Pose measures the body angle; a fast change from upright to lying,
   held for 1 s, is a fall.
6. **Rule engine**: a PPE alert needs at least 80% "not wearing" frames over 3 s; 60 s cooldown per
   worker and violation.
7. **Alerts and console**: siren and voice warning (Kannada, Hindi, Tamil, Odia), photo and SQLite
   log, Telegram message; FastAPI web console with live view, incidents, zone editor and reports.

Tools: Python, Ultralytics YOLOv8, BoT-SORT, OpenCV, MediaPipe, SQLite, FastAPI, HTML/CSS/JavaScript,
pygame, Telegram Bot API.

## 6. Results and Discussion

**Detection accuracy on 74 unseen test images**

| Class | Precision | Recall | mAP50 |
| --- | --- | --- | --- |
| Hardhat | 0.97 | 0.84 | 0.91 |
| Safety Vest | 0.89 | 0.89 | 0.91 |
| NO-Safety Vest | 0.93 | 0.76 | 0.81 |
| Person | 0.79 | 0.78 | 0.86 |
| NO-Hardhat | 0.79 | 0.56 | 0.52 |

**System performance**
- About 8 detections per second on a 4-core CPU (112 ms per frame, full two-stage pipeline).
- An alert is raised in under 3 ms; photo, log, sound and Telegram run in the background.
- Runs fully offline; 94 automated tests pass.

**Discussion**
- Helmets and vests are detected reliably (0.91 mAP50). Bare heads (NO-Hardhat, 0.52) are the weakest
  class: fewer training examples and small heads at a distance.
- Two-stage detection and 3-second voting reduce false alarms from single-frame mistakes; a worker
  who cannot be seen clearly is "can't tell", not "violation".
- Limits: accuracy drops for small or hidden workers, night scenes and fisheye cameras; zones assume a
  fixed camera.
- Future work: retrain with frames from the site's own cameras; test falls with real people.

## 7. References

[1] G. Jocher, A. Chaurasia, and J. Qiu, "Ultralytics YOLOv8," version 8.0.0, 2023. [Online].
Available: https://github.com/ultralytics/ultralytics

[2] N. Aharon, R. Orfaig, and B.-Z. Bobrovsky, "BoT-SORT: Robust Associations Multi-Pedestrian
Tracking," arXiv preprint arXiv:2206.14651, 2022.
