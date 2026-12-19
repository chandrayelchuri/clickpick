# Third-party components

| Component | Used for | Licence |
|---|---|---|
| [YuNet face detector](https://github.com/opencv/opencv_zoo/tree/main/models/face_detection_yunet) (`clickpick/models/face_detection_yunet_2023mar.onnx`, included) | finding faces | MIT |
| [MediaPipe Face Landmarker](https://ai.google.dev/edge/mediapipe/solutions/vision/face_landmarker) (`face_landmarker.task`, downloaded by `scripts/download_models.py`) | scoring how closed each eye is | Apache-2.0 |
| [MediaPipe](https://github.com/google-ai-edge/mediapipe) | running the landmark model | Apache-2.0 |
| [OpenCV](https://opencv.org/) | image loading, face detection | Apache-2.0 |
| [pywebview](https://github.com/r0x0r/pywebview) | desktop window | BSD-3-Clause |
| [Pillow](https://python-pillow.org/), [NumPy](https://numpy.org/) | images | MIT-CMU / BSD-3-Clause |
| [Send2Trash](https://github.com/arsenetar/send2trash) | moving photos to the Trash | BSD-3-Clause |

The closed-eye accuracy test uses faces from the **Closed Eyes in the Wild (CEW)** research dataset
(Song et al., Nanjing University of Aeronautics and Astronautics). The dataset is **not** included in this repository;
the test skips itself unless you point `CEW_DIR` at your own copy.
