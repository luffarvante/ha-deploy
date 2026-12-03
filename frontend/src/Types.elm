module Types exposing
    ( Change
    , CoreCheckOutcome(..)
    , CoreStartResult(..)
    , DeployOutcome(..)
    , DeploySuccess
    , GateVerdict(..)
    , GitState(..)
    , PreviewReadyData
    , PublishDiff(..)
    , PublishFile
    , PublishOutcome(..)
    , PublishPreview(..)
    , PublishSuccess
    , PushOutcome(..)
    , StatusView
    )


type alias Change =
    { status : String
    , path : String
    }


type GitState
    = Clean String
    | UntrackedOnly String (List Change)
    | OnlyAdditions String (List Change)
    | OnlyDeletions String (List Change)
    | ContainsUpdates String (List Change)
    | Diverged String Int Int
    | BehindOrigin String Int
    | AheadOfOrigin String Int
    | FetchFailed String
    | AuthError String
    | StatusFailed String


type GateVerdict
    = GatePass
    | GateBlocked String GitState


type alias StatusView =
    { state : GitState
    , gate : GateVerdict
    }


type alias PublishFile =
    { status : String
    , path : String
    }


type alias PreviewReadyData =
    { branch : String
    , ahead : Int
    , behind : Int
    , files : List PublishFile
    , previewId : String
    }


type PublishPreview
    = PreviewReady PreviewReadyData
    | PreviewBlocked String


type PublishDiff
    = DiffText String String
    | DiffBinary String
    | DiffFailed String


type alias PublishSuccess =
    { branch : String
    , commit : String
    , pushed : Int
    }


type PublishOutcome
    = PublishInvalid String
    | PublishBlocked String
    | PublishStale String
    | PublishStageFailed String
    | PublishCommitFailed String
    | PublishCommitReadFailed String
    | PublishPushFailed String String
    | PublishSucceeded PublishSuccess


type PushOutcome
    = PushSucceeded String Int
    | PushBlocked String
    | PushFailed String
    | PushNothing String


type CoreCheckOutcome
    = CoreCheckPassed
    | CoreCheckFailed String


type CoreStartResult
    = CoreStarted
    | CoreStartFailed String


type alias DeploySuccess =
    { output : String
    , backup : String
    }


type DeployOutcome
    = DeploySucceeded DeploySuccess
    | BlockedBeforeBackup String GitState
    | BlockedByBackup String
    | BlockedByStop String String
    | BlockedAfterStop String GitState String CoreStartResult
    | BlockedByPull String String String CoreStartResult
    | BlockedByVerify String String (List String) String CoreStartResult
    | BlockedByStart String String String
