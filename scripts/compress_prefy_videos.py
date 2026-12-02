"""
scripts/compress_prefy_videos.py — PROPOSAL. NOT YET RUN FOR REAL.
Pending explicit authorization before any execution against S3 (the
welcome/es sample was already tested LOCALLY, outside this script, and
approved on quality — 88.7% smaller, visually indistinguishable from the
original at Prefy's real 320px display size, audio technically clean:
same sample count, no clipping, matching volume).

Batch-transcodes the 60 existing Prefy HeyGen videos (30 languages x 2
contexts: "welcome" and "campaign") from their current ~158-180MB,
1080p-equivalent, ~8-9.5Mbps H.264 originals down to 480p H.264 +
faststart — uploading each result to a NEW S3 key, alongside the
original, which is NEVER overwritten, deleted, or renamed. The
originals remain in S3 untouched, serving as the backup.

Measured against the real files (read-only ffprobe metadata probe before
the approved sample test; exact figures confirmed by actually
downloading and transcoding welcome/es for real):

    context   resolution   fps  video bitrate  audio bitrate  duration  size
    welcome   1920x1080    25   ~7.87 Mbps      ~127 kbps      165.6s   158MB
    campaign  1080x1920    25   ~9.32 Mbps      ~127 kbps      153.1s   172MB

welcome/es at 480p (real result, not an estimate): 854x480, 165.56s
(exact match, no drift), 18.7MB — 11.3% of the original.

WHAT THIS SCRIPT DOES NOT DO:
  - Does not touch main.py's PREFY_WELCOME_S3_KEY_BY_LANG /
    PREFY_CAMPAIGN_S3_KEY_BY_LANG tables (it only READS them, via static
    AST extraction below — never imports main.py, which would require a
    live database connection at import time).
  - Does not change which S3 key /prefy/video/{context}/{lang} resolves
    to. Switching production over to the compressed versions is a
    SEPARATE, later, explicit code change in main.py, reviewed on its
    own merits, only after the compressed files are uploaded and
    spot-checked against the real originals.
  - Does not delete, overwrite, or rename anything in S3 —
    compressed_key_for() asserts the new key can never equal the
    original as a structural safety net, not just a design intent.
  - Does not deploy anything.

RESUMABILITY — before doing any work for a given (video, target)
combination, the script checks (head_object) whether that exact
compressed key already exists in S3. If it does, that one is skipped —
no re-download, no re-transcode, no re-upload. This means an
interruption (crash, Ctrl-C, lost connection, closed laptop) at ANY
point requires no special recovery: re-run the exact same command, and
everything already uploaded is skipped automatically, picking up only
what's left.

DISK SPACE — each (video, target) job downloads into its own
tempfile.TemporaryDirectory(), deleted the instant that job finishes.
Real peak usage at any moment is one original (~160-180MB) plus its
in-progress compressed output — never the full ~10GB of all 60
originals at once. The script still checks for >=2GB free before
starting (a deliberately generous margin) and aborts loudly, before
downloading anything, if that's not available.

REQUIRES, before running for real (not --dry-run):
  - ffmpeg installed locally (confirmed already available in this
    session: /opt/homebrew/bin/ffmpeg).
  - `pip install boto3`.
  - PREFY_AWS_ACCESS_KEY_ID / PREFY_AWS_SECRET_ACCESS_KEY in the
    environment. The existing production credentials are confirmed
    (this session) to have working s3:GetObject on this bucket AND were
    used for the real welcome/es download in the approved sample test.
    Whether they ALSO have s3:PutObject has NOT been verified yet — the
    first real (non-dry-run) invocation will reveal this immediately on
    its first upload attempt; --dry-run never needs write access at all.

USAGE:
    # 1. See the full plan for all 60, touching nothing:
    python3 scripts/compress_prefy_videos.py --dry-run

    # 2. The full batch, 480p only (the approved resolution):
    python3 scripts/compress_prefy_videos.py --target 480p

    # If interrupted for any reason, re-run the EXACT same command —
    # already-uploaded videos are detected and skipped automatically.
"""
import argparse
import ast
import os
import subprocess
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
MAIN_PY = REPO_ROOT / 'main.py'


def _extract_key_tables():
    """Statically extracts PREFY_WELCOME_S3_KEY_BY_LANG and
    PREFY_CAMPAIGN_S3_KEY_BY_LANG from main.py's REAL source via the
    `ast` module — the same technique this repo's own test suite already
    uses throughout. Never imports main.py (which needs a live database
    connection at import time, via its module-level
    Base.metadata.create_all(bind=engine) call) and never hand-retypes
    the 60 keys, so this can never silently drift from the committed
    source of truth. Verified against the real file: returns exactly 30
    + 30 entries, byte-identical to main.py's own tables, including the
    one key with the documented mixed-Unicode-normalization filename."""
    src = MAIN_PY.read_text(encoding='utf-8')
    tree = ast.parse(src)
    prefixes = {}
    tables = {}
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Assign) and len(node.targets) == 1):
            continue
        name = getattr(node.targets[0], 'id', None)
        if name in ('_PREFY_WELCOME_S3_PREFIX', '_PREFY_CAMPAIGN_S3_PREFIX'):
            prefixes[name] = ast.literal_eval(node.value)
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Assign) and len(node.targets) == 1):
            continue
        name = getattr(node.targets[0], 'id', None)
        if name in ('PREFY_WELCOME_S3_KEY_BY_LANG', 'PREFY_CAMPAIGN_S3_KEY_BY_LANG'):
            prefix_name = '_PREFY_WELCOME_S3_PREFIX' if 'WELCOME' in name else '_PREFY_CAMPAIGN_S3_PREFIX'
            ns = {prefix_name: prefixes[prefix_name]}
            exec(compile(ast.Module(body=[node], type_ignores=[]), '<extract>', 'exec'), ns)
            tables[name] = ns[name]
    return tables['PREFY_WELCOME_S3_KEY_BY_LANG'], tables['PREFY_CAMPAIGN_S3_KEY_BY_LANG']


# Bitrate choices below follow standard talking-head/low-motion-content
# encoding guidance (this content is a near-static HeyGen avatar with
# lip movement — not high-motion footage, so it compresses very cleanly
# at these rates without visible artifacts at Prefy's actual on-screen
# size). -2 in the scale filter preserves each video's OWN aspect ratio/
# orientation (welcome's 16:9 landscape, campaign's 9:16 portrait) —
# never forces one onto the other.
TARGETS = {
    '720p': {'scale_h': 720, 'video_bitrate': '1500k', 'audio_bitrate': '96k', 'suffix': '_720p'},
    '480p': {'scale_h': 480, 'video_bitrate': '800k',  'audio_bitrate': '96k', 'suffix': '_480p'},
}

BUCKET = os.getenv('PREFY_MEDIA_S3_BUCKET', 'preferendum-prefy')


def compressed_key_for(original_key: str, suffix: str) -> str:
    """Same directory, same base filename, with the target suffix
    inserted before the extension — e.g.
    '.../Prefy_bienvenida....mp4' -> '.../Prefy_bienvenida..._480p.mp4'.
    Never computes or touches the ORIGINAL key."""
    base, ext = original_key.rsplit('.', 1)
    new_key = f'{base}{suffix}.{ext}'
    # Defense in depth: even a future bug in this function (e.g. an empty
    # suffix) must never be able to produce the SAME key as the original
    # — this assertion makes that structurally impossible to miss.
    assert new_key != original_key, f'compressed key must differ from the original: {original_key!r}'
    return new_key


def already_uploaded(s3_read, key: str) -> bool:
    """RESUMABILITY — checked before doing any work for a given target.
    If a previous run already uploaded this exact compressed key, skip
    straight past it: no re-download of the (~160-180MB) original, no
    re-transcode, no re-upload. Re-running the exact same command after
    an interruption (crash, Ctrl-C, lost connection) naturally picks up
    only what's left — no separate "resume" flag or state file needed.
    Uses the READ credentials (broad read on the prefy/ prefix) since the
    scoped upload-only credentials have no HeadObject/GetObject permission
    at all — any error here (403, 404, or otherwise) safely defaults to
    "not yet uploaded," which at worst re-attempts a harmless re-upload."""
    try:
        s3_read.head_object(Bucket=BUCKET, Key=key)
        return True
    except Exception:
        return False


def process_job(s3_read, s3_write, original_key: str, target_names: list, dry_run: bool):
    """Downloads the original AT MOST once per job (regardless of how
    many target resolutions are requested) and transcodes it to each
    target still missing from that single local copy — generating 480p
    AND 720p in the same run must never pay for the ~160-180MB download
    twice, and resuming a partially-done job must never re-download an
    original whose only remaining target was already uploaded.

    DISK SPACE — the downloaded original and every transcoded output
    live inside one tempfile.TemporaryDirectory(), scoped to THIS single
    job only, deleted the moment this function returns (success or
    failure) — never accumulated across jobs. Peak usage at any instant
    is one original (~160-180MB) plus its in-progress output (~15-30MB
    for 480p) — a few hundred MB at most, never the full ~10GB of all 60
    originals at once, regardless of batch size."""
    if dry_run:
        # Dry-run never touches S3 at all (no client exists yet at this
        # point — see main()) — shows the FULL plan regardless of what
        # may already be uploaded, since its purpose is "what would this
        # command do," not "what's left to do."
        for t in target_names:
            target = TARGETS[t]
            new_key = compressed_key_for(original_key, target['suffix'])
            print(f'[DRY RUN] s3://{BUCKET}/{original_key}')
            print(f'       -> s3://{BUCKET}/{new_key}  ({target["scale_h"]}p, {target["video_bitrate"]} video + {target["audio_bitrate"]} audio)')
        return

    pending = [t for t in target_names if not already_uploaded(s3_read, compressed_key_for(original_key, TARGETS[t]['suffix']))]
    if not pending:
        print('  already done (every target exists in S3) — skipping, no download needed')
        return

    with tempfile.TemporaryDirectory() as tmp:
        src_path = os.path.join(tmp, 'src.mp4')
        print(f'  downloading original ({original_key}) ...')
        s3_read.download_file(BUCKET, original_key, src_path)
        orig_size = os.path.getsize(src_path)
        for t in pending:
            target = TARGETS[t]
            new_key = compressed_key_for(original_key, target['suffix'])
            dst_path = os.path.join(tmp, f'out_{t}.mp4')
            print(f'  transcoding to {target["scale_h"]}p ...')
            subprocess.run([
                'ffmpeg', '-y', '-i', src_path,
                '-vf', f'scale=-2:{target["scale_h"]}',
                '-c:v', 'libx264', '-b:v', target['video_bitrate'],
                '-preset', 'slow', '-profile:v', 'main', '-pix_fmt', 'yuv420p',
                '-c:a', 'aac', '-b:a', target['audio_bitrate'],
                '-movflags', '+faststart',
                dst_path,
            ], check=True, capture_output=True)
            new_size = os.path.getsize(dst_path)
            print(f'  uploading -> s3://{BUCKET}/{new_key} ...')
            s3_write.upload_file(dst_path, BUCKET, new_key, ExtraArgs={'ContentType': 'video/mp4'})
            print(f'  {orig_size/1e6:.1f}MB -> {new_size/1e6:.1f}MB ({100*new_size/orig_size:.0f}% of original)')
            os.remove(dst_path)  # freed immediately, not held until the whole job ends


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--target', choices=['480p', '720p', 'both'], default='480p')
    parser.add_argument('--dry-run', action='store_true', help='print the plan, touch nothing')
    parser.add_argument('--only-lang', default=None, help='process just one language code first, for a spot check')
    parser.add_argument('--only-context', choices=['welcome', 'campaign'], default=None)
    args = parser.parse_args()

    welcome, campaign = _extract_key_tables()
    tables = {'welcome': welcome, 'campaign': campaign}
    if args.only_context:
        tables = {args.only_context: tables[args.only_context]}

    jobs = [(ctx, lang, key) for ctx, table in tables.items() for lang, key in table.items()
            if not args.only_lang or lang == args.only_lang]
    target_names = ['480p', '720p'] if args.target == 'both' else [args.target]

    print(f'{len(jobs)} source video(s) x {len(target_names)} target(s) = {len(jobs) * len(target_names)} operation(s)')

    if not args.dry_run:
        # DISK SPACE — each job uses its own tempfile.TemporaryDirectory(),
        # cleaned up the moment that job finishes (see process_job's own
        # docstring), so this never needs to hold all 60 originals at
        # once. The real peak is one original (~160-180MB) plus its
        # in-progress compressed output at a time. 2GB free is a
        # generous, explicit safety margin well above that real peak —
        # this check exists so a genuinely-full disk fails LOUDLY and
        # immediately, before any download, rather than partway through
        # file #37 with a confusing OSError.
        import shutil as _shutil
        free_bytes = _shutil.disk_usage(tempfile.gettempdir()).free
        MIN_FREE_BYTES = 2 * 1024 * 1024 * 1024
        print(f'Free disk space on {tempfile.gettempdir()}: {free_bytes / 1e9:.1f} GB')
        if free_bytes < MIN_FREE_BYTES:
            raise SystemExit(
                f'Only {free_bytes / 1e9:.1f} GB free — need at least {MIN_FREE_BYTES / 1e9:.0f} GB '
                f'(real peak usage per job is well under 1GB; this margin is deliberately generous). Aborting before downloading anything.'
            )
        import boto3
        # Two separate credential pairs by design: the existing
        # production reader (broad read on prefy/, no write access) does
        # all downloads and the resumability HeadObject check; a
        # temporary, separately-created upload-only user (PutObject
        # scoped to prefy/*_480p.mp4 only, no read access at all) does
        # every upload. Neither credential pair can do what the other
        # does, so originals can never be overwritten even in principle.
        s3_read = boto3.client(
            's3',
            aws_access_key_id=os.environ['PREFY_AWS_ACCESS_KEY_ID'],
            aws_secret_access_key=os.environ['PREFY_AWS_SECRET_ACCESS_KEY'],
        )
        s3_write = boto3.client(
            's3',
            aws_access_key_id=os.environ['PREFY_UPLOAD_AWS_ACCESS_KEY_ID'],
            aws_secret_access_key=os.environ['PREFY_UPLOAD_AWS_SECRET_ACCESS_KEY'],
        )
    else:
        s3_read = s3_write = None

    for ctx, lang, key in jobs:
        print(f'[{ctx}/{lang}]')
        process_job(s3_read, s3_write, key, target_names, args.dry_run)


if __name__ == '__main__':
    main()
