import {
  Component,
  ElementRef,
  EventEmitter,
  Input,
  OnInit,
  OnChanges,
  Output,
  SimpleChanges,
  ViewChild,
  ChangeDetectionStrategy
} from "@angular/core";
@Component({
    selector: "chat-input-text",
    templateUrl: "chat-input-text.component.html",
    styleUrls: ["./chat-input-text.component.scss"],
    changeDetection: ChangeDetectionStrategy.Eager,
    standalone: false
})
export class ChatInputTextComponent implements OnInit, OnChanges {
    @Output() public send = new EventEmitter();
    @Input() public inputType = "text";
    @Input() public numberMax = 100;
    @Input() public numberStep = "any";
    @Input() public pholder!: string;
    @Input() public initialValue?: string;
    @Input() public readOnly!: boolean;
    @Input() public canSend: boolean = true;
    @Input() public sendBlocked = false;

    @ViewChild("message", { static: true }) message!: ElementRef;
    @ViewChild("buttons") buttons!: ElementRef;

    ngOnInit() {
        if (this.initialValue !== undefined) this.message.nativeElement.value = this.initialValue;
    }

    public getMessage() {
        return this.message.nativeElement.value;
    }

    public clearMessage() {
        this.message.nativeElement.value = "";
    }

    onSubmit() {
        const message = this.getMessage();
        if (!this.canSend || this.sendBlocked || message.trim() === "") {
            return;
        }
        this.send.emit({ message });
    }

    ngOnChanges(changes: SimpleChanges) {
        if (changes["pholder"] && this.pholder) {
            this.message.nativeElement.value = this.pholder;
            this.message.nativeElement.focus();
        }
    }
}
