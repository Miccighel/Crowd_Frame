import {
  Component,
  EventEmitter,
  Input,
  Output,
  ViewEncapsulation, OnInit,
  ChangeDetectionStrategy
} from "@angular/core";

@Component({
    selector: "chat-input-select",
    templateUrl: "chat-input-select.component.html",
    encapsulation: ViewEncapsulation.None,
    styleUrls: ["./chat-input-select.component.css"],
    changeDetection: ChangeDetectionStrategy.Eager,
    standalone: false
})
export class ChatInputSelectComponent implements OnInit {
    @Input() public options: { label: string; value: any }[];
    @Input() public readOnly!: boolean;
    @Input() public initialValue?: string;
    @Output() public send = new EventEmitter();
    public selected: { label: string; value: any } | undefined;

    onSubmit() {
        if (this.readOnly || !this.selected) return;
        this.send.emit({ message: this.selected });
    }

    ngOnInit() {
        this.selected = this.options?.find(option => option.value === this.initialValue);
    }

}
