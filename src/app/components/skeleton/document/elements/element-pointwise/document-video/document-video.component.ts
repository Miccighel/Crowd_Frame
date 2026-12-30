import {
  Component,
  EventEmitter,
  Input,
  OnInit,
  Output,
  ChangeDetectionStrategy
} from '@angular/core';

@Component({
  selector: 'app-document-video',
  templateUrl: './document-video.component.html',
  styleUrls: ['./document-video.component.scss'],
  changeDetection: ChangeDetectionStrategy.Eager,
  standalone: false
})
export class DocumentVideoComponent implements OnInit {
  /* #################### INPUTS #################### */
  @Input() src!: string;       // Video source URL
  @Input() docIndex!: number;  // Index of the document
  @Input() attrName!: string;  // Attribute identifier
  @Input() portrait = false;   // Whether to apply portrait styles
  @Input() poster?: string;    // Optional poster image
  @Input() captions?: string;  // Optional VTT captions

  /* #################### OUTPUTS #################### */
  @Output() completed = new EventEmitter<void>();
  @Output() metadataLoaded = new EventEmitter<{
    docIndex: number;
    attrName: string;
    isPortrait: boolean;
    duration: number;
    src: string;
  }>();

  /* #################### LOCAL FLAGS #################### */
  loaded = true;           // Video element should always load immediately
  videoReady = false;      // True when the video can play
  isPlaying = false;       // Toggles when the user plays/pauses
  private emittedMetadata = false; // Prevents multiple metadata emissions

  constructor() {}

  ngOnInit(): void {
    // No lazy loading needed with CloudFront delivery
  }

  /** Emits video metadata when available (e.g., dimensions) */
  handleMetadata(video: HTMLVideoElement): void {
    if (this.emittedMetadata) return;
    this.emittedMetadata = true;

    // Ensure we start paused & unmuted
    try {
      video.pause();
      video.currentTime = 0;
      video.muted = false;
    } catch {}

    const isPortrait = video.videoHeight > video.videoWidth;
    this.metadataLoaded.emit({
      docIndex: this.docIndex,
      attrName: this.attrName,
      isPortrait,
      duration: video.duration,
      src: this.src
    });
  }

  /** Seeking to the end also fires ended. Check the ranges actually played. */
  onEnded(video: HTMLVideoElement): void {
    const played = video.played;
    if (played.length === 1 && played.start(0) === 0 && played.end(0) >= video.duration - 0.05) {
      this.completed.emit();
    }
  }

  /** Called when the video is ready to play */
  onCanPlay(): void {
    this.videoReady = true;
  }
}
