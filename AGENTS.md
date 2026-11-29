# Agent Instructions: MoveMint

## Project Overview

MoveMint is a univeristy project proposing a web app that helps older adults practice preventative strength, balance, and mobility exercises at home.

## Planned Technology and Features

- React frontend, Python backend, and AWS hosting and data storage.
- Camera-based pose estimation using MediaPipe
- Real-time exercise-form feedback, range-of-motion tracking, repetition counting, and text-to-speech coaching.
- Exercise progress tracking and session summaries for caregivers and clinicians.
- Fall detection with alerts to a trusted family member.

## Data

### Exercise Form Data to Train ML Models
- 2 pipelines to ingest, clean, & normalize data: 1 for existing pre-processed joint data (might not use mediapipe), 1 for analyzing videos (YouTube, etc).
- All data must be cleaned and follow schema as listed in `data_pipeline/diagrams/data-schema.dbml`
- All data must be normalized and be in world coordinates, matching the format of MediaPipe
- Data is located in `data/`
- Current sample dataset is from: https://pmc.ncbi.nlm.nih.gov/articles/PMC5773117. We only need sit-to-stand exercise