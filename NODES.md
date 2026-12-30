# LC123 node inventory

**165 Python nodes** + **7 JS-only** · version 1.58.34

Registered class IDs: 168 (165 nodes, LCChangeStepCount as a second name for LC Sigma Resample, and 2 deprecated nodes that still load in old workflows).

## LC123/Flux 3 (3)

- `LCBoundingBoxes`: LC Bounding Boxes 🔲
- `LCFlux3LayoutPrompt`: LC Flux 3 Layout Prompt 🗺️
- `LCFlux3ReferenceLatent`: LC Flux 3 Reference Latent 🖼️

## LC123/Krea 2 (1)

- `LCKrea2BoxPrompt`: LC Krea2 Box Prompt 🔲

## LC123/Regional Canvas/Anima (1)

- `AnimaRegionalCanvasInline`: LC Anima Regional Inline Canvas

## LC123/Regional Canvas/Krea2 (1)

- `Krea2RegionalCanvasInline`: LC Krea2 Regional Inline Canvas

## LC123/conditioning (8)

- `LCNegative`: LC Negative
- `LCPositive`: Prompt
- `LCPromptToConditioningZero`: LC Prompt to Conditioning + Zero
- `LCReferenceLatent`: LC Reference Latent
- `LCPromptToConditioning`: Prompt to Conditioning
- `LCWeightedPrompt`: LC Weighted Prompt ⚖️
- `LCAddWeights`: LC Add Weights ⚖️
- `LCAnimaBoxPrompt`: LC Anima Box Prompt 🔲

## LC123/image (56)

- `LCApplyLUT`: LC Apply LUT
- `LCAspectRatioPipeIn`: LC Aspect Ratio Pipe (In/Edit)
- `LCAspectRatioPipe`: LC Aspect Ratio Pipe Out
- `LCAutoWhiteBalance`: LC Auto White Balance
- `LCBatchImage`: LC Batch Image 🖼️
- `LCImageStitchMulti`: LC Image Stitch Multi 🖼️🪡
- `LCBloom`: LC Bloom
- `LCChromaticAberration`: LC Chromatic Aberration
- `LCColorMatch`: LC Color Match 🎨
- `LCDepthFX`: LC Depth FX 🌫️
- `LCDimensionResize`: LC Dimension Resize 📐
- `LCDirectionalBlur`: LC Directional Blur
- `LCDynamicOverlay`: LC Dynamic Overlay
- `LCFilmGrain`: LC Film Grain
- `LCFilmGrainVideo`: LC Film Grain (Video) 🎞️
- `LCFilmStockBW`: LC Film Stock (B&W)
- `LCFilmStockColor`: LC Film Stock (Color)
- `LCGetImage`: LC Get Image 📐
- `LCImageAdjust`: LC Image Adjust
- `LCImageBatchFromFolder`: LC Image Batch From Folder 📂
- `LCBatchImageComparer`: LC Image Compare 🔎
- `LCImageCrop`: LC Image Crop 🖼️🔪
- `LCImageDenoise`: LC Image Denoise
- `LCImageDesaturate`: LC Image Desaturate
- `LCImageGrid`: LC Image Grid 🖼️
- `LCImageLabel`: LC Image Label
- `LCImagePass`: LC Image Pass
- `LCImageRGB`: LC Image RGB
- `LCImageSplit`: LC Image Split 🖼️
- `LCImageToTotalMegapixels`: LC Image to Total Megapixels 📐
- `LCImageMaskResize`: LC Image-Mask Resize 📐
- `LCRTXSuperResolution`: LC RTX Super Resolution ⚡
- `LCLastImageHolder`: LC Last Image Holder
- `LCLensFX`: LC Lens FX (deprecated) *(hidden from search)*
- `LCLensProfile`: LC Lens Profile
- `LCLiftGammaGain`: LC Lift Gamma Gain
- `LCLightingControlV2`: LC Lighting Control V2 🔦
- `LCRelight`: LC Lighting Control 🔦 (deprecated)
- `LCPhoneFilters`: LC Phone Filters 📱
- `LegendEffects`: Legend Effects 🪄
- `LCPhoneLook`: LC Photo Style 📷
- `LCPreviewImage`: LC Preview Image 🖼️
- `LCPreviewMask`: LC Preview Mask 🎭
- `LCClarity`: LC Sharpen Pro
- `LCSkinBeauty`: LC Skin Beauty ✨
- `LCSkinUpscale`: LC Skin Upscale
- `LCSkinTexture`: LC Skin Texture ✨ (BETA)
- `LCTextOverlay`: LC Text Overlay
- `LCToneMatch`: LC Tone Match
- `LCVibrance`: LC Vibrance
- `LCNaturalLook`: LC Natural Look 🍃
- `LCVignette`: LC Vignette
- `LCWatermark`: LC Watermark 💧
- `AspectRatioSimplifier`: 📐 LC Aspect Ratio Simplifier
- `LCAspectRatioPipeOut`: 📐 LC Aspect Ratio Simplifier (pipe)
- `LCSkinMaster`: LC Skin Master ✨ (BETA)

## LC123/io (4)

- `LCAdvancedFolder`: LC Advanced Folder 📂
- `LCEasyFolder`: LC Easy Folder 📂
- `LCSaveImage`: LC Save Image 💾
- `LCSaveImageMetadata`: LC Save Metadata 🏷️

## LC123/latent (1)

- `LCDenoise`: LC Denoise 💉

## LC123/loaders (5)

- `LCApplyLoraStack`: LC Apply LoRA Stack 🎚️
- `LCLoraLoaderStack`: LC LoRA Loader Stack 🎚️
- `LCLoraLoader`: LC LoRA Loader 🎚️
- `LCLoraLoaderSingle`: LC LoRA Loader (single) 🎚️
- `LCMossfetVAELoader`: (Down)load MOSSFET VAE

## LC123/mask (1)

- `LCMaskPass`: LC Mask Pass

## LC123/MOSS Image (1)

- `LCMOSSLayoutPrompt`: LC MOSS Layout Prompt 🗺️

## LC123/optimizer (6)

- `LCOptimizer`: LC Model Optimizer ⚡
- `LCOptimizerPipe`: LC Model Optimizer (pipe) ⚡
- `LCOptimizerVideo`: LC Model Optimizer Video ⚡
- `LCOptimizerVideoPipe`: LC Model Optimizer Video (pipe) ⚡
- `LCOptimizerDual`: LC Dual Model Optimizer ⚡⚡
- `LCModelOptimizerPassthrough`: LC Model Optimizer (passthrough) ⚡

## LC123/pipe (10)

- `LCDetailPipeOut`: LC Detail Pipe Out
- `LCImageRefPipeIn`: LC Image Ref Pipe In 🖼️
- `LCImageRefPipeOut`: LC Image Ref Pipe Out 🖼️
- `LCMiniMaxH3Pipe`: LC MiniMax H3 Pipe
- `LCMiniMaxH3PipeOut`: LC MiniMax H3 Pipe Out
- `LCMiniMaxH3PipeOutV2`: LC MiniMax H3 Pipe Out V2
- `LCMiniMaxH3PipeV2`: LC MiniMax H3 Pipe V2
- `LCPipeCombine`: LC Pipe Combine
- `LCPipeEdit`: LC Pipe (in/edit)
- `LCPipeOut`: LC Pipe Out

## LC123/prompt (10)

- `LCColorPalette`: 🎨LC Color Palette
- `LCWildcard`: 🎲LC Wildcard
- `LCCamera`: 🗒️LC Camera
- `LCLighting`: 🗒️LC Lighting
- `LCSceneBuilder`: 🗒️LC Scene Builder
- `LCStyleSelector`: 🗒️LC Style Selector
- `LCSubject`: 🗒️LC Subject
- `LCSubjectArray`: 🗒️LC Subject Array
- `LCPromptAssembler`: 🧩LC Prompt Assembler
- `LCPromptList`: LC Prompt List 🗒️

## LC123/sampling (16)

- `LCBasicScheduler`: LC Basic Scheduler
- `LCDetailDaemon`: LC Detail Daemon (BETA)
- `LCDetailDaemonModel`: LC Detail Daemon (model) (BETA)
- `LCSpeedBoost`: LC Speed Boost (BETA) 🚀
- `LCSpeedBoostKSampler`: LC Speed Boost 🚀 KSampler (BETA)
- `LCSamplerConfigure`: LC Sampler Configure
- `LCSamplerConfigurePipeOut`: LC Sampler Configure (pipe)
- `LCSamplerConfigurePipe`: LC Sampler Configure Pipe Out
- `LCSamplerConfigureSimple`: LC Sampler Configure Simple
- `LCSamplerConfigureSimplePipeOut`: LC Sampler Configure Simple (pipe)
- `LCSigmaCurve`: LC Sigma Curve
- `LCSigmaResample`: LC Sigma Resample
- `LCChangeStepCount`: LC Sigma Resample
- `LCSigmas`: LC Sigmas (BETA)
- `LCSplitSigmaScheduler`: LC Split Sigma Scheduler
- `LCSplitSigmasAdvanced`: LC Split Sigmas (Advanced)

## LC123/text (2)

- `LCCivitaiStrip`: CivitAI 🚩🔪
- `LCWidgetToString`: LC Widget To String

## LC123/utils (40)

- `LCAnyEmptyBool`: LC Any Empty Bool
- `LCAnyEmptyFloat`: LC Any Empty Float
- `LCAnyEmptyInt`: LC Any Empty Int
- `LCIndexSwitch`: LC Any Index Switch
- `LCAnySwitch`: LC AnySwitch
- `LCBoolean`: LC Boolean
- `LCBooleanFlip`: LC Boolean Flip
- `LCBooleanSwitch`: LC Boolean Switch
- `LCBooleanValue`: LC Boolean Value
- `LCBypassRelay`: LC Bypass Relay
- `LCComboSelector`: LC Combo Selector
- `LCCustomCombo`: LC Custom Combo
- `LCCustomComboPanel`: LC Custom Combo Panel
- `LCFloatCompare`: LC Float Compare
- `LCIntCompare`: LC Int Compare
- `LCIntSplit`: LC Int Split
- `LCInvertBoolean`: LC Invert Boolean
- `LCIsBypassedOrMuted`: LC Is Bypassed / Muted
- `LCJoinStrings`: LC Join Strings 🔗
- `LCLabel`: LC Label 🏷️
- `LCModelInfo`: LC Model Info ℹ️
- `LCNodeSnapshot`: LC Node Snapshot 📋
- `LCNotify`: LC Notify 🔊
- `LCSamplerScheduler`: LC Sampler Scheduler ⚙️
- `LCSeedJump`: LC Seed Jump 🌱
- `LCShowAny`: LC Show Any 🔤
- `LCShowText`: LC Show Text 🔤
- `LCSlider`: LC Slider
- `LCSizePad`: LC Size Pad 📐
- `LCLight`: LC 🚦
- `LCControlPanel`: LC Control Panel 🎛️
- `LCTimer`: LC Timer ⏱️
- `LCStop`: LC Stop 🛑
- `LCBatchGate`: LC Batch Gate 🚦
- `LCPreviewGate`: LC Preview Gate 🛑
- `LCTextRemove`: LC Text Remove 🔪
- `LCTextReplace`: LC Text Replace ✂️
- `LCDuplicateTags`: LC ✂️ Duplicate Tags 🏷️
- `LCVRAMCacheClear`: LC VRAM Cache Clear
- `LCSeed`: 🌱LC Seed
- `LC123SaveText`: 📝 LC Save Text
- `LCGate`: LC Gate 🚧

## JS-only (no Python class, 7)

- LC Bypasser
- LC Mute
- LC Groups Bypasser
- LC Easy Group Bypasser
- LC Easy Bypasser
- LC Bypasser Panel
- LC Note 📝

> Comfy Registry discovers nodes from `NODE_CLASS_MAPPINGS` at publish time; this file is a human-readable inventory. Manager “node count” depends on a successful registry publish, not this list alone.
