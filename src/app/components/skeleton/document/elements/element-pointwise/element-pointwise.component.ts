/* Core */
import {
  ChangeDetectorRef,
  Component,
  ElementRef,
  EventEmitter,
  Input,
  OnInit,
  Output, ViewChild,
  ChangeDetectionStrategy
} from '@angular/core';

/* Services */
import {SectionService} from '../../../../../services/section.service';
import {UtilsService} from '../../../../../services/utils.service';
import {DeviceDetectorService} from 'ngx-device-detector';

/* Models */
import {Task} from '../../../../../models/skeleton/task';
import {AttributeMain, AttributePost} from '../../../../../models/skeleton/task-settings';
import {Worker} from '../../../../../models/worker/worker';

export interface FollowingAssessmentState {
    postAssessmentIndex: number;
}

@Component({
    selector: 'app-element-pointwise',
    templateUrl: './element-pointwise.component.html',
    styleUrls: ['./element-pointwise.component.scss', '../../document.component.scss'],
    changeDetection: ChangeDetectionStrategy.Eager,
    standalone: false
})
export class ElementPointwiseComponent implements OnInit {
    /* #################### SERVICES & CORE STUFF #################### */
    changeDetector: ChangeDetectorRef;
    deviceDetectorService: DeviceDetectorService;
    sectionService: SectionService;
    utilsService: UtilsService;

    /* #################### INPUTS #################### */
    @Input() worker: Worker;
    @Input() documentIndex: number;
    @Input() postAssessment: boolean;
    @Input() postAssessmentIndex: number;
    @Input() canContinueAssessment = false;
    @Input() followingAssessmentAllowed = false;
    @Input() navigationSignal: { action: 'Next' | 'Back' | 'Finish', trigger: number };


    /* #################### LOCAL ATTRIBUTES #################### */
    task: Task;
    attributeForPostAssessment: AttributePost;
    hasNonVideos: boolean;
    isPortraitVideo: { [key: string]: boolean } = {};
    @ViewChild('container', {static: true}) container!: ElementRef;

    /* #################### EMITTERS #################### */
    @Output() followingAssessmentAllowedEmitter: EventEmitter<FollowingAssessmentState>;

    constructor(
        changeDetector: ChangeDetectorRef,
        deviceDetectorService: DeviceDetectorService,
        sectionService: SectionService,
        utilsService: UtilsService,
        private elementRef: ElementRef
    ) {
        this.changeDetector = changeDetector;
        this.deviceDetectorService = deviceDetectorService;
        this.sectionService = sectionService;
        this.utilsService = utilsService;
        this.task = sectionService.task;
        this.followingAssessmentAllowedEmitter = new EventEmitter<FollowingAssessmentState>();
        this.hasNonVideos = this.task.settings.attributesMain.some(attr => !attr.is_video);
    }

    ngOnInit(): void {
        this.attributeForPostAssessment = this.task.getAttributeForPostAssessmentStep(this.postAssessmentIndex - 1);
    }

    public unlockNextRepetition(): void {
        this.followingAssessmentAllowedEmitter.emit({postAssessmentIndex: this.postAssessmentIndex - 1});
    }

    public isAttributeVideo(attr: AttributeMain): boolean {
        return attr.is_video;
    }

    public hasRenderableNonVideoAttributes(documentIndex: number): boolean {
        return this.task.settings.attributesMain
            .filter(attr => !attr.is_video)
            .some(attr =>
                this.task.checkCurrentTaskType(this.task.documents[documentIndex], attr.show)
            );
    }

    public youtubeEmbedUrl(source: unknown): string | null {
        if (typeof source !== 'string') return null;
        let url: URL;
        try {
            url = new URL(source.startsWith('//') ? 'https:' + source : source);
        } catch {
            return null;
        }
        if (url.protocol !== 'https:' && url.protocol !== 'http:') return null;

        const shortLink = ['youtu.be', 'www.youtu.be'].includes(url.hostname);
        const privacyEnhanced = ['youtube-nocookie.com', 'www.youtube-nocookie.com'].includes(url.hostname);
        const youtubeLink = ['youtube.com', 'www.youtube.com', 'm.youtube.com'].includes(url.hostname);
        if (!youtubeLink && !shortLink && !privacyEnhanced) return null;

        const path = url.pathname.replace(/\/$/, '');
        const origin = privacyEnhanced ? 'https://www.youtube-nocookie.com' : 'https://www.youtube.com';
        if (!shortLink && /^\/embed(?:\/[\w-]+)?$/.test(path)) {
            return origin + path + url.search + url.hash;
        }
        if (privacyEnhanced) return null;

        let videoId: string | null | undefined;
        if (shortLink) videoId = /^\/([\w-]+)$/.exec(path)?.[1];
        else if (path === '/watch') videoId = url.searchParams.get('v');
        else videoId = /^\/shorts\/([\w-]+)$/.exec(path)?.[1];
        if (!videoId || !/^[\w-]+$/.test(videoId)) return null;

        const embedUrl = new URL(origin + '/embed/' + videoId);
        const start = url.searchParams.get('start') || url.searchParams.get('t') ||
            new URLSearchParams(url.hash.slice(1)).get('t') || '';
        const parts = /^(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s)?$/.exec(start);
        const seconds = /^\d+$/.test(start) ? Number(start) :
            Number(parts?.[1] ?? 0) * 3600 + Number(parts?.[2] ?? 0) * 60 + Number(parts?.[3] ?? 0);
        if (seconds > 0 && Number.isSafeInteger(seconds)) embedUrl.searchParams.set('start', String(seconds));
        return embedUrl.href;
    }

    public onVideoMetadataLoadedFromChild(event: {
        docIndex: number;
        attrName: string;
        isPortrait: boolean;
        duration: number;
        src: string;
    }): void {
        const key = `${event.docIndex}-${event.attrName}`;
        this.isPortraitVideo[key] = event.isPortrait;
        this.limitTimestampToVideo(event.docIndex, event.duration);

        if (event.isPortrait) {
            const wrapper = this.elementRef.nativeElement.querySelector(
                `[data-video-key="${key}"]`
            )?.closest('.video-wrapper') as HTMLElement;

            if (wrapper) {
                wrapper.style.setProperty('--bg-url', `url('${event.src}')`);
            }
        }
    }

    private limitTimestampToVideo(documentIndex: number, duration: number): void {
        const max = this.task.dimensionIntervalMaxValues?.[documentIndex];
        if (!Number.isFinite(duration) || duration <= 0 || max == null || duration >= max) return;

        /* The task has one timestamp range per document. */
        if (this.task.getVideoAttributes(documentIndex).length !== 1) return;

        this.task.dimensionIntervalMaxValues[documentIndex] = duration;
        const min = this.task.dimensionIntervalMinValues[documentIndex];
        this.task.dimensionIntervalMinValues[documentIndex] = Math.min(min, duration);
    }

}
