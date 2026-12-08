import type {WorkerSettings} from "./worker-settings";

interface WorkerProperties extends Record<string, unknown> {
    cf_ip?: string | null;
    ipify_ip?: string | null;
    cf_uag?: string | null;
    ngx_user_agent?: string | null;
    nav_user_agent?: string | null;
}

interface WorkerNetworkInfo {
    ip: string | null | undefined;
    source: 'cf' | 'ipify';
}

interface WorkerUserAgent {
    uag: string | null | undefined;
    source: 'cf' | 'ngx' | 'nav';
}

export type WorkerUrlParameters = Record<string, string>;

type WorkerTimestamp = string | number | null;

export interface WorkerParticipationData extends Record<string, unknown> {
    identifier?: string;
    unit_id?: string;
    token_input?: string;
    token_output?: string;
    status_code?: string;
    platform?: string;
    paid?: string | boolean;
    in_progress?: string | boolean;
    position_current?: string | number;
    access_counter?: string | number;
    try_current?: string | number;
    try_left?: string | number;
    time_arrival?: WorkerTimestamp;
    time_completion?: WorkerTimestamp;
    time_removal?: WorkerTimestamp;
    time_expiration?: WorkerTimestamp;
    time_expiration_nearest?: WorkerTimestamp;
}

export class Worker {

    public settings: WorkerSettings

    identifier: string;
    identifiersProvided: Array<string>;
    folder: string
    paramsFetched: WorkerParticipationData
    propertiesFetched: WorkerProperties

    latitude: number
    longitude: number
    altitude: number
    accuracy: number
    altitudeAccuracy: number
    heading: number

    error: unknown

    constructor(urlParams: WorkerUrlParameters) {
        this.paramsFetched = {...urlParams}
        for (const [param, value] of Object.entries(urlParams ?? {})) {
            if (param.toLowerCase().includes('identifier'))
                this.identifier = value
        }
        this.propertiesFetched = {}
        this.identifiersProvided = []
    }

    public setParameter<K extends string>(name: K, value: WorkerParticipationData[K]) {
        this.paramsFetched[name] = value
    }

    public getParameter<K extends string>(name: K): WorkerParticipationData[K] {
        return this.paramsFetched[name]
    }

    public updateProperties(source: string, propertiesData: unknown) {

        let unwantedProperties = [
            "registerProtocolHandler",
            "requestMediaKeySystemAccess",
            "sendBeacon",
            "plugins",
            "presentation",
            "unregisterProtocolHandler",
            "vibrate",
            "getUserMedia",
            "webkitGetUserMedia",
            "hid",
            "bluetooth",
            "clipboard",
            "credentials",
            "languages",
            "locks",
            "managed",
            "mediaCapabilities",
            "mediaDevices",
            "mediaSession",
            "mimeTypes",
            "permissions",
            "serviceWorker",
            "scheduling",
            "serial",
            "usb",
            "userActivation",
            "userAgentData",
            "virtualKeyboard",
            "wakeLock",
            "webkitPersistentStorage",
            "webkitTemporaryStorage",
            "xr"
        ]

        if (source.toLowerCase() == 'ipify') {
            for (const [property, value] of Object.entries(propertiesData as Record<string, unknown>)) {
                if (!unwantedProperties.includes(property)) {
                    this.propertiesFetched[`ipify_${this.convertToSnakeCase(property)}`] = value
                }
            }
        }

        if (source.toLowerCase() == 'cloudflare') {
            for (let property of (propertiesData as string).toString().split(/\n/)) {
                if (property.length > 0 && !unwantedProperties.includes(property)) {
                    this.propertiesFetched[`cf_${this.convertToSnakeCase(property.split("=")[0])}`] = property.split("=")[1]
                }
            }
        }

        if (source.toLowerCase() == 'navigator') {
            const navigatorProperties = propertiesData as Record<string, unknown>;
            for (let property in navigatorProperties) {
                if (!unwantedProperties.includes(property)) {
                    const data = navigatorProperties[property]
                    if (typeof data != "function") {
                        if (typeof data == "object") {
                            for (let propertySub in data) {
                                const dataSub = (navigatorProperties[property] as Record<string, unknown>)[propertySub]
                                if (typeof dataSub != "function") {
                                    if (!(propertySub.includes('zone_symbol'))) {
                                        this.propertiesFetched[`nav_${this.convertToSnakeCase(property.split("=")[0])}_${this.convertToSnakeCase(propertySub.split("=")[0])}`] = dataSub
                                    }
                                }
                            }
                        } else {
                            if (!(property.includes('zone_symbol'))) {
                                this.propertiesFetched[`nav_${this.convertToSnakeCase(property.split("=")[0])}`] = navigatorProperties[property]
                            }
                        }
                    }
                }
            }
        }
        if (source.toLowerCase() == 'ngxdevicedetector') {
            for (const [property, value] of Object.entries(propertiesData as Record<string, unknown>)) {
                if (!unwantedProperties.includes(property)) {
                    this.propertiesFetched[`ngx_${this.convertToSnakeCase(property)}`] = value
                }
            }
        }
        if (source.toLowerCase() == 'error') {
            this.error = propertiesData
        }

    }

    public storeIdentifiersProvided(identifierProvided: string, identifiersProvided?: string): string {
        if (identifiersProvided) {
            const identifiersProvidedAll = identifiersProvided.split(':::');
            for (const id of identifiersProvidedAll) {
                if (!this.identifiersProvided.includes(id)) {
                    this.identifiersProvided.push(id);
                }
            }
        }
        if (!this.identifiersProvided.includes(identifierProvided)) {
            this.identifiersProvided.push(identifierProvided);
        }
        return this.identifiersProvided.join(':::');
    }

    public getIP(): WorkerNetworkInfo {
        const {cf_ip, ipify_ip} = this.propertiesFetched;
        return cf_ip ? {ip: cf_ip, source: 'cf'} : {ip: ipify_ip, source: 'ipify'};
    }

    public getUAG(): WorkerUserAgent {
        const {cf_uag, ngx_user_agent, nav_user_agent} = this.propertiesFetched;
        if (cf_uag) return {uag: cf_uag, source: 'cf'};
        if (ngx_user_agent) return {uag: ngx_user_agent, source: 'ngx'};
        return {uag: nav_user_agent, source: 'nav'};
    }

    getPositionCurrent(): number {
        return parseInt(String(this.getParameter('position_current')))
    }

    prettyTimeArrival(): string {
        return this.prettyTime(this.getParameter('time_arrival'))
    }

    prettyTimeCompletion(): string {
        return this.prettyTime(this.getParameter('time_completion'))
    }

    prettyTimeRemoval(): string {
        return this.prettyTime(this.getParameter('time_removal'))
    }

    prettyTimeExpiration(): string {
        return this.prettyTime(this.getParameter('time_expiration'))
    }

    private prettyTime(value: WorkerTimestamp | undefined): string {
        return new Date(value === null ? 0 : value ?? NaN).toLocaleString()
    }

    convertToSnakeCase(property: string) {
        return property.replace(/(?:^|\.?)([A-Z])/g, function (_x, _y) {
            return "_" + _y.toLowerCase()
        }).replace(/^_/, "")
    }

}
