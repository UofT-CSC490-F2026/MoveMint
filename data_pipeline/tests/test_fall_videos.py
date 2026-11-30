from data_pipeline.fall_videos import read_labels


def test_read_labels_keeps_each_frames_lying_label(tmp_path):
    (tmp_path / "urfall-cam0-falls.csv").write_text("fall-01,1,-1,3.1\nfall-01,2,0,3.0\nfall-01,3,1,2.9\n")
    (tmp_path / "urfall-cam0-adls.csv").write_text("adl-01,1,-1,3.1\n")
    assert read_labels(tmp_path) == {"fall-01": {1: -1, 2: 0, 3: 1}, "adl-01": {1: -1}}


def test_read_labels_without_files_is_empty(tmp_path):
    assert read_labels(tmp_path) == {}
