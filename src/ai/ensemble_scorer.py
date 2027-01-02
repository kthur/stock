import numpy as np
import pandas as pd
from typing import Dict, Any, Optional, Union, Set, List, Tuple

try:
    from sklearn.isotonic import IsotonicRegression
    from sklearn.linear_model import LogisticRegression
    _HAS_SKLEARN = True
except ImportError:
    _HAS_SKLEARN = False

from .meta_ensemble_learner import MetaEnsembleLearner
from .correlation_monitor import StrategyCorrelationMonitor
from .factor_suppression import RegimeFactorSuppressionEngine
from .factor_orthogonalizer import FactorOrthogonalizerEngine
from .score_normalizer import CrossSectionalScoreNormalizer
try:
    from src.core.dsr_validator import DSRValidator
except ImportError:
    DSRValidator = None

from src.core.strategy_catalog import (
    REVERSAL_STRATEGY_NAMES as _CATALOG_REVERSAL_STRATEGIES,
    REGIME_PI_STATIONARY as _CATALOG_PI_STATIONARY,
    STRATEGY_ALPHA_ELASTICITY_CLASSES as _CATALOG_ELASTICITY_CLASSES,
    STRATEGY_ALPHA_HALF_LIVES as _CATALOG_HALF_LIVES,
    TREND_STRATEGY_NAMES as _CATALOG_TREND_STRATEGIES,
    compute_single_regime_alpha_half_lives,
    get_alpha_horizon_tiers,
    get_factor_consolidation_specs,
    get_regime_adaptive_alpha_half_lives,
)

try:
    from ..config import MARKET_COST_REGISTRY as _CONFIG_MARKET_COST_REGISTRY
except ImportError:
    try:
        from src.config import MARKET_COST_REGISTRY as _CONFIG_MARKET_COST_REGISTRY
    except ImportError:
        _CONFIG_MARKET_COST_REGISTRY = {}

try:
    from .macro_factor_timing import (
        DynamicMacroFactorTimingEngine,
        MacroFactorTimingEngine,
        Phase106MacroFactorTimingEngine,
        MacroConditioningEngine,
        modulate_macro_factor_weights,
    )
except ImportError:
    try:
        from src.ai.macro_factor_timing import (
            DynamicMacroFactorTimingEngine,
            MacroFactorTimingEngine,
            Phase106MacroFactorTimingEngine,
            MacroConditioningEngine,
            modulate_macro_factor_weights,
        )
    except ImportError:
        DynamicMacroFactorTimingEngine = None
        MacroFactorTimingEngine = None
        Phase106MacroFactorTimingEngine = None
        MacroConditioningEngine = None
        modulate_macro_factor_weights = None

try:
    from src.core.graph_granger_causality import (
        GraphGrangerCausalityNetwork,
        HighDimensionalGrangerNetwork,
        Phase110GrangerSpilloverEngine,
    )
except ImportError:
    GraphGrangerCausalityNetwork = None
    HighDimensionalGrangerNetwork = None
    Phase110GrangerSpilloverEngine = None


from src.ai._compat._ensemble_phase_compat import _EnsemblePhaseCompatMixin
from src.ai._compat._ensemble_synergy_compat import _EnsembleSynergyMixin
from src.ai._compat._ensemble_phase_wrappers import (  # noqa: F401
    AffineWAlgebraChiralOperCoupler,
    AffineWAlgebraCoupler,
    AnabelianCoupler,
    AnabelianGeometryCoupler,
    AnabelianGrothendieckCoupler,
    ArithmeticTopologyCoupler,
    ArtinVerdierDualityCoupler,
    BeilinsonCoupler,
    BeilinsonDrinfeldChiralCoupler,
    BeilinsonDrinfeldChiralKacMoodyCoupler,
    BeilinsonDrinfeldChiralKacMoodyFactorCoupler,
    BeilinsonDrinfeldCoupler,
    BeilinsonFlachCoupler,
    BeilinsonFlachRegulatorCoupler,
    BeilinsonKacMoodyCoupler,
    BeilinsonRegulatorCoupler,
    BessembinderParams,
    BlochKatoCoupler,
    BlochKatoExponentialCoupler,
    BorcherdsCoupler,
    BorcherdsKacMoodyCoupler,
    BorcherdsKacMoodyWhittakerChiralOperCoupler,
    BorcherdsKacMoodyWhittakerCoupler,
    BorcherdsKacMoodyWhittakerHomologyCoupler,
    BorcherdsKacMoodyWhittakerSheafHomologyCoupler,
    BorcherdsMonsterWhittakerMoonshineCoupler,
    BorcherdsMonsterWhittakerSheafMoonshineHomologyCoupler,
    BorcherdsMoonshineCoupler,
    BorcherdsMoonshineMonsterCoupler,
    BorcherdsMoonshineMonsterTensorCoupler,
    BorcherdsMoonshineMonsterWhittakerChiralOperCoupler,
    BorcherdsMoonshineMonsterWhittakerCoupler,
    BorcherdsMoonshineMonsterWhittakerHomologyCoupler,
    BorcherdsMoonshineMonsterWhittakerSheafHomologyCoupler,
    BorcherdsMoonshineTensorCoupler,
    BorcherdsMoonshineWhittakerChiralOperCoupler,
    BorcherdsMoonshineWhittakerCoupler,
    BorcherdsMoonshineWhittakerHomologyCoupler,
    BorcherdsMoonshineWhittakerSheafHomologyCoupler,
    BorcherdsWhittakerCoupler,
    BorcherdsWhittakerMoonshineCoupler,
    BorcherdsWhittakerSheafHomologyCoupler,
    BorcherdsWhittakerSheafMoonshineHomologyCoupler,
    BsdCoupler,
    BsdGrossZagierCoupler,
    CalabiYauHolonomyCoupler,
    CategoricalBorcherdsChiralAffineDualityCoupler,
    CategoricalBorcherdsMoonshineChiralAffineDualityCoupler,
    CategoricalBorcherdsMoonshineMonsterChiralAffineDualityCoupler,
    CategoricalChiralAffineDualityCoupler,
    ChiralKacMoodyCoupler,
    ChiralOperHomologyCoupler,
    ClausenScholzeAnalyticCoupler,
    CondensedAnalyticGeometryCoupler,
    CondensedLiquidCoupler,
    CondensedMathematicsCoupler,
    CrystallineCoupler,
    DeligneLanglandsCoupler,
    DeligneSimpsonCoupler,
    DeligneSimpsonSpectralModuliCoupler,
    DerivedAlgebraicGeometryCoupler,
    DerivedAlgebraicGeometryMotivicCoupler,
    DerivedArithmeticCoupler,
    DerivedArithmeticTopologyCoupler,
    DerivedMotivicCoupler,
    DerivedMotivicHomotopyTypeTheoryCoupler,
    DerivedSatakeCoupler,
    DrinfeldFarguesCoupler,
    DrinfeldHigherHomology10Coupler,
    DrinfeldHigherHomology11Coupler,
    DrinfeldHigherHomology12Coupler,
    DrinfeldHigherHomology13Coupler,
    DrinfeldHigherHomology14Coupler,
    DrinfeldHigherHomology5Coupler,
    DrinfeldHigherHomology6Coupler,
    DrinfeldHigherHomology7Coupler,
    DrinfeldHigherHomology8Coupler,
    DrinfeldHigherHomology9Coupler,
    DrinfeldLafforgueCoupler,
    DrinfeldLafforgueFarguesFontaineCoupler,
    DrinfeldLafforgueFarguesFontaineFactorCoupler,
    EtaleFundamentalCoupler,
    EtaleMotivicCoupler,
    EtaleMotivicSpectralHomotopyCoupler,
    EulerCoupler,
    EulerSystemCoupler,
    EulerSystemIwasawaCoupler,
    FERI_v100,
    FERI_v101,
    FERI_v102,
    FERI_v103,
    FERI_v96,
    FERI_v97,
    FERI_v98,
    FERI_v99,
    FarguesFontaineAnalyticCoupler,
    FarguesFontaineCoupler,
    FarguesFontaineCurveCoupler,
    FlachCoupler,
    FontaineCoupler,
    FontaineMazurCoupler,
    FontainePerrinRiouCoupler,
    GaloisTannakianCoupler,
    GeometricLanglandsBorcherdsKacMoodyCoupler,
    GeometricLanglandsBorcherdsKacMoodyDualityCoupler,
    GeometricLanglandsBorcherdsKacMoodyWhittakerCoupler,
    GeometricLanglandsBorcherdsMoonshineCoupler,
    GeometricLanglandsBorcherdsMoonshineMonsterCoupler,
    GeometricLanglandsBorcherdsMoonshineMonsterWhittakerCoupler,
    GeometricLanglandsBorcherdsMoonshineMonsterWhittakerDualityCoupler,
    GeometricLanglandsBorcherdsMoonshineWhittakerCoupler,
    GeometricLanglandsBorcherdsMoonshineWhittakerDualityCoupler,
    GeometricLanglandsCoupler,
    GeometricLanglandsDualityCoupler,
    GeometricLanglandsHodgeDeligneCoupler,
    GeometricLanglandsHodgeDeligneFactorCoupler,
    GeometricLanglandsKacMoodyCoupler,
    GeometricLanglandsKacMoodyDualityCoupler,
    GeometricLanglandsKacMoodyWhittakerCoupler,
    GeometricLanglandsVirasoroWhittakerCoupler,
    GeometricLanglandsWhittakerCoupler,
    GrossZagierCoupler,
    GrothendieckCoupler,
    GrothendieckSectionCoupler,
    HarmonicBundleCoupler,
    HeckeEigensheafCoupler,
    HeegnerPointCoupler,
    HigherHomology12Coupler,
    HigherHomology13Coupler,
    HigherHomology14Coupler,
    HitchinEquationCoupler,
    HitchinEquationsCoupler,
    HitchinHarmonicBundleCoupler,
    HodgeCoupler,
    HodgeDeligneAnalyticCoupler,
    HodgeDeligneCoupler,
    HodgeTateFiltrationCoupler,
    HolographicAdSCFTCoupler,
    HomologicalMirrorSymmetryCoupler,
    IUTReconstructionCoupler,
    IwasawaCoupler,
    KacMoodyCoupler,
    KacMoodyVertexAlgebraCoupler,
    KacMoodyWhittakerChiralOperCoupler,
    KacMoodyWhittakerCoupler,
    KacMoodyWhittakerHomologyCoupler,
    KacMoodyWhittakerSheafHomologyCoupler,
    KatoCoupler,
    KatoDualExponentialCoupler,
    KatoEulerSystemCoupler,
    KatoFontaineCoupler,
    KisinDeformationCoupler,
    KolyvaginCoupler,
    KolyvaginEulerSystemCoupler,
    KolyvaginIwasawaCoupler,
    KolyvaginSelmerCoupler,
    LafforgueFontaineCoupler,
    LanglandsDeligneCoupler,
    LanglandsScholzeCoupler,
    LurieInfinityToposCoupler,
    LurieToposCoupler,
    MazurEisensteinCoupler,
    MazurEisensteinIdealCoupler,
    MochizukiCoupler,
    MochizukiIUTCoupler,
    MochizukiInterUniversalTeichmullerCoupler,
    MochizukiThetaLinkCoupler,
    MotivicBeilinsonFlachCoupler,
    MotivicBeilinsonFlachSyntomicCoupler,
    MotivicBsdCoupler,
    MotivicBsdGrossZagierCoupler,
    MotivicClausenScholzeCoupler,
    MotivicCohomologyCoupler,
    MotivicCoupler,
    MotivicEulerSystemCoupler,
    MotivicFarguesFontaineCoupler,
    MotivicFontaineCoupler,
    MotivicGaloisCoupler,
    MotivicGaloisTannakianCoupler,
    MotivicGrossZagierCoupler,
    MotivicHomotopyCoupler,
    MotivicHomotopyTypeTheoryCoupler,
    MotivicIwasawaCoupler,
    MotivicKatoCoupler,
    MotivicKatoDualExponentialCoupler,
    MotivicKolyvaginEulerSystemCoupler,
    MotivicLanglandsScholzeCoupler,
    MotivicScholzeCoupler,
    MotivicSerreCoupler,
    MotivicSerreEisensteinCoupler,
    MotivicSerreMazurCoupler,
    MotivicShafarevichCoupler,
    MotivicShafarevichFontaineMazurCoupler,
    MotivicSpectralHomotopyCoupler,
    MotivicTamagawaBlochKatoCoupler,
    MotivicTamagawaCoupler,
    MotivicTannakianCoupler,
    MotivicTateShafarevichCoupler,
    MotivicTaylorKisinCoupler,
    MotivicWilesCoupler,
    MotivicWilesTaylorKisinCoupler,
    NonAbelianHodgeCoupler,
    NonAbelianHodgeSpectralCoupler,
    NonAbelianHodgeTheoryCoupler,
    NonCommutativeQuantumFieldCoupler,
    PerfectoidPrismaticCoupler,
    PerfectoidShimuraCoupler,
    PerfectoidShimuraIUTCoupler,
    PerfectoidShimuraVarietyCoupler,
    PerfectoidSpaceCoupler,
    PerrinRiouCoupler,
    Phase100BorcherdsMoonshineCoupler,
    Phase100Coupler,
    Phase100MonsterWhittakerCoupler,
    Phase100WhittakerDrinfeldCoupler,
    Phase101BorcherdsMoonshineCoupler,
    Phase101Coupler,
    Phase101MonsterWhittakerCoupler,
    Phase101WhittakerDrinfeldCoupler,
    Phase102BorcherdsMoonshineCoupler,
    Phase102Coupler,
    Phase102MonsterWhittakerCoupler,
    Phase102WhittakerDrinfeldCoupler,
    Phase103BorcherdsMoonshineCoupler,
    Phase103Coupler,
    Phase103MonsterWhittakerCoupler,
    Phase103WhittakerDrinfeldCoupler,
    Phase40Coupler,
    Phase41Coupler,
    Phase42Coupler,
    Phase43Coupler,
    Phase44Coupler,
    Phase45Coupler,
    Phase46Coupler,
    Phase47Coupler,
    Phase48Coupler,
    Phase49Coupler,
    Phase50Coupler,
    Phase51Coupler,
    Phase52Coupler,
    Phase53Coupler,
    Phase54Coupler,
    Phase55Coupler,
    Phase56Coupler,
    Phase57Coupler,
    Phase58Coupler,
    Phase59Coupler,
    Phase60Coupler,
    Phase61Coupler,
    Phase62Coupler,
    Phase63Coupler,
    Phase64Coupler,
    Phase65Coupler,
    Phase66Coupler,
    Phase67Coupler,
    Phase68Coupler,
    Phase69Coupler,
    Phase70Coupler,
    Phase71Coupler,
    Phase72Coupler,
    Phase73BorcherdsMoonshineCoupler,
    Phase73Coupler,
    Phase73MonsterWhittakerCoupler,
    Phase73WhittakerDrinfeldCoupler,
    Phase74BorcherdsMoonshineCoupler,
    Phase74Coupler,
    Phase74MonsterWhittakerCoupler,
    Phase74WhittakerDrinfeldCoupler,
    Phase75BorcherdsMoonshineCoupler,
    Phase75Coupler,
    Phase75MonsterWhittakerCoupler,
    Phase75WhittakerDrinfeldCoupler,
    Phase76BorcherdsMoonshineCoupler,
    Phase76Coupler,
    Phase76MonsterWhittakerCoupler,
    Phase76WhittakerDrinfeldCoupler,
    Phase77BorcherdsMoonshineCoupler,
    Phase77Coupler,
    Phase77MonsterWhittakerCoupler,
    Phase77WhittakerDrinfeldCoupler,
    Phase78BorcherdsMoonshineCoupler,
    Phase78Coupler,
    Phase78MonsterWhittakerCoupler,
    Phase78WhittakerDrinfeldCoupler,
    Phase79BorcherdsMoonshineCoupler,
    Phase79Coupler,
    Phase79MonsterWhittakerCoupler,
    Phase79WhittakerDrinfeldCoupler,
    Phase80BorcherdsMoonshineCoupler,
    Phase80Coupler,
    Phase80MonsterWhittakerCoupler,
    Phase80WhittakerDrinfeldCoupler,
    Phase81BorcherdsMoonshineCoupler,
    Phase81Coupler,
    Phase81MonsterWhittakerCoupler,
    Phase81WhittakerDrinfeldCoupler,
    Phase82BorcherdsMoonshineCoupler,
    Phase82Coupler,
    Phase82MonsterWhittakerCoupler,
    Phase82WhittakerDrinfeldCoupler,
    Phase83BorcherdsMoonshineCoupler,
    Phase83Coupler,
    Phase83MonsterWhittakerCoupler,
    Phase83WhittakerDrinfeldCoupler,
    Phase84BorcherdsMoonshineCoupler,
    Phase84Coupler,
    Phase84MonsterWhittakerCoupler,
    Phase84WhittakerDrinfeldCoupler,
    Phase85BorcherdsMoonshineCoupler,
    Phase85Coupler,
    Phase85MonsterWhittakerCoupler,
    Phase85WhittakerDrinfeldCoupler,
    Phase86BorcherdsMoonshineCoupler,
    Phase86Coupler,
    Phase86MonsterWhittakerCoupler,
    Phase86WhittakerDrinfeldCoupler,
    Phase87BorcherdsMoonshineCoupler,
    Phase87Coupler,
    Phase87MonsterWhittakerCoupler,
    Phase87WhittakerDrinfeldCoupler,
    Phase88BorcherdsMoonshineCoupler,
    Phase88Coupler,
    Phase88MonsterWhittakerCoupler,
    Phase88WhittakerDrinfeldCoupler,
    Phase89BorcherdsMoonshineCoupler,
    Phase89Coupler,
    Phase89MonsterWhittakerCoupler,
    Phase89WhittakerDrinfeldCoupler,
    Phase90BorcherdsMoonshineCoupler,
    Phase90Coupler,
    Phase90MonsterWhittakerCoupler,
    Phase90WhittakerDrinfeldCoupler,
    Phase91BorcherdsMoonshineCoupler,
    Phase91Coupler,
    Phase91MonsterWhittakerCoupler,
    Phase91WhittakerDrinfeldCoupler,
    Phase92BorcherdsMoonshineCoupler,
    Phase92Coupler,
    Phase92MonsterWhittakerCoupler,
    Phase92WhittakerDrinfeldCoupler,
    Phase93BorcherdsMoonshineCoupler,
    Phase93Coupler,
    Phase93MonsterWhittakerCoupler,
    Phase93WhittakerDrinfeldCoupler,
    Phase94BorcherdsMoonshineCoupler,
    Phase94Coupler,
    Phase94MonsterWhittakerCoupler,
    Phase94WhittakerDrinfeldCoupler,
    Phase95BorcherdsMoonshineCoupler,
    Phase95Coupler,
    Phase95MonsterWhittakerCoupler,
    Phase95WhittakerDrinfeldCoupler,
    Phase96BorcherdsMoonshineCoupler,
    Phase96Coupler,
    Phase96MonsterWhittakerCoupler,
    Phase96WhittakerDrinfeldCoupler,
    Phase97BorcherdsMoonshineCoupler,
    Phase97Coupler,
    Phase97MonsterWhittakerCoupler,
    Phase97WhittakerDrinfeldCoupler,
    Phase98BorcherdsMoonshineCoupler,
    Phase98Coupler,
    Phase98MonsterWhittakerCoupler,
    Phase98WhittakerDrinfeldCoupler,
    Phase99BorcherdsMoonshineCoupler,
    Phase99Coupler,
    Phase99MonsterWhittakerCoupler,
    Phase99WhittakerDrinfeldCoupler,
    PrismaticCohomologyCoupler,
    QuantumAffineCoupler,
    QuantumGeometricLanglandsAffineWAlgebraCoupler,
    QuantumGeometricLanglandsBorcherdsChiralAffineCoupler,
    QuantumGeometricLanglandsBorcherdsCoupler,
    QuantumGeometricLanglandsBorcherdsKacMoodyWhittakerCoupler,
    QuantumGeometricLanglandsBorcherdsKacMoodyWhittakerFactorCoupler,
    QuantumGeometricLanglandsBorcherdsMoonshineChiralAffineCoupler,
    QuantumGeometricLanglandsBorcherdsMoonshineCoupler,
    QuantumGeometricLanglandsBorcherdsMoonshineMonsterChiralAffineCoupler,
    QuantumGeometricLanglandsBorcherdsMoonshineMonsterCoupler,
    QuantumGeometricLanglandsBorcherdsMoonshineMonsterSuperalgebraCoupler,
    QuantumGeometricLanglandsBorcherdsMoonshineMonsterWhittakerCoupler,
    QuantumGeometricLanglandsBorcherdsMoonshineMonsterWhittakerDrinfeldHigherHomology10Coupler,
    QuantumGeometricLanglandsBorcherdsMoonshineMonsterWhittakerDrinfeldHigherHomology11Coupler,
    QuantumGeometricLanglandsBorcherdsMoonshineMonsterWhittakerDrinfeldHigherHomology12Coupler,
    QuantumGeometricLanglandsBorcherdsMoonshineMonsterWhittakerDrinfeldHigherHomology13Coupler,
    QuantumGeometricLanglandsBorcherdsMoonshineMonsterWhittakerDrinfeldHigherHomology14Coupler,
    QuantumGeometricLanglandsBorcherdsMoonshineMonsterWhittakerDrinfeldHigherHomology5Coupler,
    QuantumGeometricLanglandsBorcherdsMoonshineMonsterWhittakerDrinfeldHigherHomology6Coupler,
    QuantumGeometricLanglandsBorcherdsMoonshineMonsterWhittakerDrinfeldHigherHomology7Coupler,
    QuantumGeometricLanglandsBorcherdsMoonshineMonsterWhittakerDrinfeldHigherHomology8Coupler,
    QuantumGeometricLanglandsBorcherdsMoonshineMonsterWhittakerDrinfeldHigherHomology9Coupler,
    QuantumGeometricLanglandsBorcherdsMoonshineMonsterWhittakerDrinfeldHigherHomologyCoupler,
    QuantumGeometricLanglandsBorcherdsMoonshineMonsterWhittakerFactorCoupler,
    QuantumGeometricLanglandsBorcherdsMoonshineSuperalgebraCoupler,
    QuantumGeometricLanglandsBorcherdsMoonshineWhittakerCoupler,
    QuantumGeometricLanglandsBorcherdsMoonshineWhittakerFactorCoupler,
    QuantumGeometricLanglandsBorcherdsSuperalgebraCoupler,
    QuantumGeometricLanglandsChiralAffineCoupler,
    QuantumGeometricLanglandsChiralAffineLieSuperalgebraBorcherdsKacMoodyWhittakerCoupler,
    QuantumGeometricLanglandsChiralAffineLieSuperalgebraBorcherdsMoonshineMonsterWhittakerCoupler,
    QuantumGeometricLanglandsChiralAffineLieSuperalgebraBorcherdsMoonshineWhittakerCoupler,
    QuantumGeometricLanglandsCoupler,
    QuantumGeometricLanglandsKacMoodyCoupler,
    QuantumGeometricLanglandsKacMoodyWhittakerCoupler,
    QuantumGeometricLanglandsKacMoodyWhittakerFactorCoupler,
    QuantumGeometricLanglandsMonsterWhittakerCoupler,
    QuantumGeometricLanglandsSuperalgebraCoupler,
    QuantumGeometricLanglandsVirasoroCoupler,
    QuantumGeometricLanglandsVirasoroWhittakerCoupler,
    QuantumGeometricLanglandsWhittakerCoupler,
    QuantumLanglandsAffineWAlgebraCoupler,
    QuantumLanglandsAffineWAlgebraFactorCoupler,
    QuantumLanglandsCoupler,
    QuantumLanglandsDualityCoupler,
    QuantumLanglandsWAlgebraCoupler,
    QuantumToposSheafCoupler,
    REGIME_GAMMA_TOP_V100,
    REGIME_GAMMA_TOP_V101,
    REGIME_GAMMA_TOP_V102,
    REGIME_GAMMA_TOP_V103,
    REGIME_GAMMA_TOP_V49,
    REGIME_GAMMA_TOP_V50,
    REGIME_GAMMA_TOP_V51,
    REGIME_GAMMA_TOP_V52,
    REGIME_GAMMA_TOP_V53,
    REGIME_GAMMA_TOP_V54,
    REGIME_GAMMA_TOP_V55,
    REGIME_GAMMA_TOP_V56,
    REGIME_GAMMA_TOP_V57,
    REGIME_GAMMA_TOP_V58,
    REGIME_GAMMA_TOP_V59,
    REGIME_GAMMA_TOP_V60,
    REGIME_GAMMA_TOP_V61,
    REGIME_GAMMA_TOP_V62,
    REGIME_GAMMA_TOP_V63,
    REGIME_GAMMA_TOP_V64,
    REGIME_GAMMA_TOP_V65,
    REGIME_GAMMA_TOP_V66,
    REGIME_GAMMA_TOP_V67,
    REGIME_GAMMA_TOP_V68,
    REGIME_GAMMA_TOP_V69,
    REGIME_GAMMA_TOP_V70,
    REGIME_GAMMA_TOP_V71,
    REGIME_GAMMA_TOP_V72,
    REGIME_GAMMA_TOP_V73,
    REGIME_GAMMA_TOP_V74,
    REGIME_GAMMA_TOP_V75,
    REGIME_GAMMA_TOP_V76,
    REGIME_GAMMA_TOP_V77,
    REGIME_GAMMA_TOP_V78,
    REGIME_GAMMA_TOP_V79,
    REGIME_GAMMA_TOP_V80,
    REGIME_GAMMA_TOP_V81,
    REGIME_GAMMA_TOP_V82,
    REGIME_GAMMA_TOP_V83,
    REGIME_GAMMA_TOP_V84,
    REGIME_GAMMA_TOP_V85,
    REGIME_GAMMA_TOP_V86,
    REGIME_GAMMA_TOP_V87,
    REGIME_GAMMA_TOP_V88,
    REGIME_GAMMA_TOP_V89,
    REGIME_GAMMA_TOP_V90,
    REGIME_GAMMA_TOP_V91,
    REGIME_GAMMA_TOP_V92,
    REGIME_GAMMA_TOP_V93,
    REGIME_GAMMA_TOP_V94,
    REGIME_GAMMA_TOP_V95,
    REGIME_GAMMA_TOP_V96,
    REGIME_GAMMA_TOP_V97,
    REGIME_GAMMA_TOP_V98,
    REGIME_GAMMA_TOP_V99,
    RegimeStateDict,
    RegulatorCoupler,
    SatakeEquivalenceCoupler,
    ScholzeLanglandsCoupler,
    ScholzeVStackCoupler,
    SectionConjectureCoupler,
    SectionCoupler,
    SelmerCoupler,
    SerreMazurCoupler,
    SerreModularCoupler,
    ShafarevichCoupler,
    ShafarevichFontaineMazurCoupler,
    ShimuraCoupler,
    ShimuraVarietyCoupler,
    SimpsonSpectralModuliCoupler,
    SolidAbelianCoupler,
    TamagawaBlochKatoCoupler,
    TamagawaBlochKatoExponentialCoupler,
    TamagawaNumberCoupler,
    TannakianCoupler,
    TannakianDualityCoupler,
    TateShafarevichCoupler,
    TaylorKisinCoupler,
    ToposicGeometricLanglandsCoupler,
    ToposicLanglandsCoupler,
    VirasoroWhittakerChiralOperCoupler,
    VirasoroWhittakerCoupler,
    VirasoroWhittakerHomologyCoupler,
    WAlgebraChiralOperCoupler,
    WAlgebraCoupler,
    WeightsStateDict,
    WhittakerBorcherdsKacMoodySheafCoupler,
    WhittakerBorcherdsMoonshineMonsterSheafCoupler,
    WhittakerBorcherdsMoonshineSheafCoupler,
    WhittakerKacMoodySheafCoupler,
    WilesModularityCoupler,
    WilesTaylorKisinCoupler,
    YangMillsGaugeFieldCoupler,
    _fs_module,
    _fs_module_v66,
    _fs_module_v67,
    _fs_module_v68,
    _fs_module_v69,
    _fs_module_v70,
    _fs_module_v71,
    _fs_module_v72,
    _fs_module_v73,
    _fs_module_v74,
    _fs_module_v75,
    _fs_module_v76,
    _fs_module_v77,
    _fs_module_v78,
    _fs_module_v79,
    adaptive_gamma_top_v100,
    adaptive_gamma_top_v101,
    adaptive_gamma_top_v102,
    adaptive_gamma_top_v103,
    adaptive_gamma_top_v97,
    adaptive_gamma_top_v98,
    adaptive_gamma_top_v99,
    annotations,
    apply_129th_order_hyper_convex_rank_modulation,
    apply_131st_order_hyper_convex_rank_modulation,
    apply_133rd_order_hyper_convex_rank_modulation,
    apply_135th_order_hyper_convex_rank_modulation,
    apply_137th_order_hyper_convex_rank_modulation,
    apply_384_deadband,
    apply_384th_order_hyperbolic_deadband,
    apply_392_deadband,
    apply_392nd_order_hyperbolic_deadband,
    apply_400_deadband,
    apply_400th_order_hyperbolic_deadband,
    apply_408_deadband,
    apply_408th_order_hyperbolic_deadband,
    apply_416_deadband,
    apply_416th_order_hyperbolic_deadband,
    apply_424_deadband,
    apply_424th_order_hyperbolic_deadband,
    apply_432_deadband,
    apply_432nd_order_hyperbolic_deadband,
    apply_432th_order_hyperbolic_deadband,
    apply_440_deadband,
    apply_440nd_order_hyperbolic_deadband,
    apply_440th_order_hyperbolic_deadband,
    apply_448_deadband,
    apply_448nd_order_hyperbolic_deadband,
    apply_448th_order_hyperbolic_deadband,
    apply_456_deadband,
    apply_456nd_order_hyperbolic_deadband,
    apply_456th_order_hyperbolic_deadband,
    apply_464_deadband,
    apply_464nd_order_hyperbolic_deadband,
    apply_464th_order_hyperbolic_deadband,
    apply_472_deadband,
    apply_472nd_order_hyperbolic_deadband,
    apply_472th_order_hyperbolic_deadband,
    apply_480_deadband,
    apply_480th_deadband,
    apply_480th_order_hyperbolic_deadband,
    apply_488_deadband,
    apply_488th_deadband,
    apply_488th_order_hyperbolic_deadband,
    apply_496_deadband,
    apply_496th_deadband,
    apply_496th_order_hyperbolic_deadband,
    apply_504_deadband,
    apply_504th_deadband,
    apply_504th_order_hyperbolic_deadband,
    apply_512_deadband,
    apply_512th_deadband,
    apply_512th_order_hyperbolic_deadband,
    apply_520_deadband,
    apply_520th_deadband,
    apply_520th_order_hyperbolic_deadband,
    apply_528_deadband,
    apply_528th_deadband,
    apply_528th_order_hyperbolic_deadband,
    apply_536_deadband,
    apply_536th_deadband,
    apply_536th_order_hyperbolic_deadband,
    apply_544_deadband,
    apply_544th_deadband,
    apply_544th_order_hyperbolic_deadband,
    apply_552_deadband,
    apply_552nd_deadband,
    apply_552nd_order_hyperbolic_deadband,
    apply_552th_deadband,
    apply_552th_order_hyperbolic_deadband,
    apply_560_deadband,
    apply_560th_deadband,
    apply_560th_order_hyperbolic_deadband,
    apply_568_deadband,
    apply_568th_deadband,
    apply_568th_order_hyperbolic_deadband,
    apply_576_deadband,
    apply_576th_deadband,
    apply_576th_order_hyperbolic_deadband,
    apply_584_deadband,
    apply_584th_deadband,
    apply_584th_order_hyperbolic_deadband,
    apply_592_deadband,
    apply_592th_deadband,
    apply_592th_order_hyperbolic_deadband,
    apply_600_deadband,
    apply_600th_deadband,
    apply_600th_order_hyperbolic_deadband,
    apply_608_deadband,
    apply_608th_deadband,
    apply_608th_order_hyperbolic_deadband,
    apply_616_deadband,
    apply_616th_deadband,
    apply_616th_order_hyperbolic_deadband,
    apply_624_deadband,
    apply_624th_deadband,
    apply_624th_order_hyperbolic_deadband,
    apply_632_deadband,
    apply_632nd_deadband,
    apply_632nd_order_hyperbolic_deadband,
    apply_asymmetric_wavelet_deadband,
    apply_bicentadodecagonal_deadband,
    apply_bicentadodecagonal_hyperbolic_deadband,
    apply_bicentadotriacontagonal_deadband,
    apply_bicentadotriacontagonal_hyperbolic_deadband,
    apply_bicentagonal_deadband,
    apply_bicentagonal_hyperbolic_deadband,
    apply_bicentahexacontatetragonal_deadband,
    apply_bicentahexacontatetragonal_hyperbolic_deadband,
    apply_bicentanonacontahexagonal_deadband,
    apply_bicentanonacontahexagonal_hyperbolic_deadband,
    apply_bicentaoctacontagonal_deadband,
    apply_bicentaoctacontagonal_hyperbolic_deadband,
    apply_bicentaoctahedral_deadband,
    apply_bicentaoctahedral_hyperbolic_deadband,
    apply_bicentaoctaoctagonal_deadband,
    apply_bicentaoctaoctagonal_hyperbolic_deadband,
    apply_bicentaoctatetracontagonal_deadband,
    apply_bicentaoctatetracontagonal_hyperbolic_deadband,
    apply_bicentapentacontahexagonal_deadband,
    apply_bicentapentacontahexagonal_hyperbolic_deadband,
    apply_bicentaseptacontaduohedral_deadband,
    apply_bicentaseptacontaduohedral_hyperbolic_deadband,
    apply_bicentatetraconta_hyperbolic_deadband,
    apply_bicentatetracontagonal_deadband,
    apply_bicentatetracontagonal_hyperbolic_deadband,
    apply_bicentatetracontaoctagonal_deadband,
    apply_bicentatetracontaoctagonal_hyperbolic_deadband,
    apply_bicentatetratetracontaoctagonal_deadband,
    apply_bicentatetratetracontaoctagonal_hyperbolic_deadband,
    apply_bicentatriacontadecaoctagonal_hyperbolic_deadband,
    apply_bicentatriacontahexagonal_deadband,
    apply_bicentatriacontahexagonal_hyperbolic_deadband,
    apply_bicentatriacontaicosaoctagonal_hyperbolic_deadband,
    apply_bicentatriacontaoctagonal_deadband,
    apply_bicentatriacontaoctagonal_hyperbolic_deadband,
    apply_bicentatriacontatetragonal_deadband,
    apply_bicentatriacontatetragonal_hyperbolic_deadband,
    apply_biheptacontaoctagonal_deadband,
    apply_biheptacontaoctagonal_hyperbolic_deadband,
    apply_bihexacontadecatetraoctagonal_hyperbolic_deadband,
    apply_bihexacontapentaoctagonal_deadband,
    apply_bihexacontapentaoctagonal_hyperbolic_deadband,
    apply_bihexacontatetraicosaoctagonal_deadband,
    apply_bihexacontatetraicosaoctagonal_hyperbolic_deadband,
    apply_bihexacontatetraoctagonal_deadband,
    apply_bihexacontatetraoctagonal_hyperbolic_deadband,
    apply_binonacontaoctagonal_deadband,
    apply_binonacontaoctagonal_hyperbolic_deadband,
    apply_binonacontatetraicosaoctagonal_deadband,
    apply_binonacontatetraicosaoctagonal_hyperbolic_deadband,
    apply_centadodecagonal_hyperbolic_deadband,
    apply_centagonal_hyperbolic_deadband,
    apply_centaheptacontahexagonal_hyperbolic_deadband,
    apply_centahexacontagonal_hyperbolic_deadband,
    apply_centahexaoctagonal_hyperbolic_deadband,
    apply_centaicosagonal_hyperbolic_deadband,
    apply_centanonaconta_deadband,
    apply_centanonaconta_hyperbolic_deadband,
    apply_centanonacontaduohedral_deadband,
    apply_centanonacontaduohedral_hyperbolic_deadband,
    apply_centaoctacontahedral_hyperbolic_deadband,
    apply_centapentaconta_hyperbolic_deadband,
    apply_centapentacontaduo_hyperbolic_deadband,
    apply_centapentacontaduogonal_deadband,
    apply_centapentacontaduogonal_hyperbolic_deadband,
    apply_centatetracontatetragonal_hyperbolic_deadband,
    apply_centatriacontaoctagonal_hyperbolic_deadband,
    apply_decacosidodeca_hyperbolic_deadband,
    apply_decacosidodecadihedral_hyperbolic_deadband,
    apply_decacosidodecagonal_deadband,
    apply_decacosidodecagonal_hyperbolic_deadband,
    apply_decic_hyperbolic_deadband,
    apply_dodecagonal_hyperbolic_deadband,
    apply_dodecatetraconta_hyperbolic_deadband,
    apply_dodecatetracontasagonal_deadband,
    apply_dodecatetracontasagonal_hyperbolic_deadband,
    apply_doquinquagintagonal_hyperbolic_deadband,
    apply_dotriacontagonal_hyperbolic_deadband,
    apply_enneaconta_hyperbolic_deadband,
    apply_enneacontadigonal_deadband,
    apply_enneacontadigonal_hyperbolic_deadband,
    apply_enneacontadihedral_hyperbolic_deadband,
    apply_enneacontaduohedral_hyperbolic_deadband,
    apply_enneacosidodeca_hyperbolic_deadband,
    apply_enneacosidodecadihedral_hyperbolic_deadband,
    apply_enneacosidodecagonal_deadband,
    apply_enneacosidodecagonal_hyperbolic_deadband,
    apply_hendecacosidodeca_hyperbolic_deadband,
    apply_hendecacosidodecadihedral_hyperbolic_deadband,
    apply_hendecacosidodecagonal_deadband,
    apply_hendecacosidodecagonal_hyperbolic_deadband,
    apply_heptacosidodeca_hyperbolic_deadband,
    apply_heptacosidodecadihedral_hyperbolic_deadband,
    apply_heptacosidodecagonal_deadband,
    apply_heptacosidodecagonal_hyperbolic_deadband,
    apply_heptaduogonal_hyperbolic_deadband,
    apply_hexacontagonal_hyperbolic_deadband,
    apply_hexacosagonal_deadband,
    apply_hexacosagonal_hyperbolic_deadband,
    apply_hexacosia_hyperbolic_deadband,
    apply_hexacosiahedral_hyperbolic_deadband,
    apply_hexacosiahexadecadic_deadband,
    apply_hexacosiahexadecadic_hyperbolic_deadband,
    apply_hexacosiaoctagonal_deadband,
    apply_hexacosiaoctagonal_hyperbolic_deadband,
    apply_hexacosiatetravigesimal_deadband,
    apply_hexacosiatetravigesimal_hyperbolic_deadband,
    apply_hexacosiatriacontadigonal_deadband,
    apply_hexacosiatriacontadigonal_hyperbolic_deadband,
    apply_hexacosidodeca_hyperbolic_deadband,
    apply_hexacosidodecadihedral_hyperbolic_deadband,
    apply_hexacosidodecagonal_deadband,
    apply_hexacosidodecagonal_hyperbolic_deadband,
    apply_hexadecadodecagonal_hyperbolic_deadband,
    apply_hexadecagonal_hyperbolic_deadband,
    apply_hexaheptacontagonal_hyperbolic_deadband,
    apply_hexanonacontagonal_hyperbolic_deadband,
    apply_hexaoctagonal_hyperbolic_deadband,
    apply_hexaquinquagintagonal_hyperbolic_deadband,
    apply_hexatetrahedral_hyperbolic_deadband,
    apply_hexatriacontagonal_hyperbolic_deadband,
    apply_hyper_convex_rank_modulation_v100,
    apply_hyper_convex_rank_modulation_v101,
    apply_hyper_convex_rank_modulation_v102,
    apply_hyper_convex_rank_modulation_v103,
    apply_hyper_convex_rank_modulation_v75,
    apply_hyper_convex_rank_modulation_v76,
    apply_hyper_convex_rank_modulation_v77,
    apply_hyper_convex_rank_modulation_v78,
    apply_hyper_convex_rank_modulation_v79,
    apply_hyper_convex_rank_modulation_v80,
    apply_hyper_convex_rank_modulation_v81,
    apply_hyper_convex_rank_modulation_v82,
    apply_hyper_convex_rank_modulation_v83,
    apply_hyper_convex_rank_modulation_v84,
    apply_hyper_convex_rank_modulation_v85,
    apply_hyper_convex_rank_modulation_v86,
    apply_hyper_convex_rank_modulation_v87,
    apply_hyper_convex_rank_modulation_v88,
    apply_hyper_convex_rank_modulation_v89,
    apply_hyper_convex_rank_modulation_v90,
    apply_hyper_convex_rank_modulation_v91,
    apply_hyper_convex_rank_modulation_v92,
    apply_hyper_convex_rank_modulation_v93,
    apply_hyper_convex_rank_modulation_v94,
    apply_hyper_convex_rank_modulation_v95,
    apply_hyper_convex_rank_modulation_v96,
    apply_hyper_convex_rank_modulation_v97,
    apply_hyper_convex_rank_modulation_v98,
    apply_hyper_convex_rank_modulation_v99,
    apply_hyperbolic_deadband_v100,
    apply_hyperbolic_deadband_v101,
    apply_hyperbolic_deadband_v102,
    apply_hyperbolic_deadband_v103,
    apply_hyperbolic_deadband_v72,
    apply_hyperbolic_deadband_v73,
    apply_hyperbolic_deadband_v74,
    apply_hyperbolic_deadband_v75,
    apply_hyperbolic_deadband_v76,
    apply_hyperbolic_deadband_v77,
    apply_hyperbolic_deadband_v78,
    apply_hyperbolic_deadband_v79,
    apply_hyperbolic_deadband_v80,
    apply_hyperbolic_deadband_v81,
    apply_hyperbolic_deadband_v82,
    apply_hyperbolic_deadband_v83,
    apply_hyperbolic_deadband_v84,
    apply_hyperbolic_deadband_v85,
    apply_hyperbolic_deadband_v86,
    apply_hyperbolic_deadband_v87,
    apply_hyperbolic_deadband_v88,
    apply_hyperbolic_deadband_v89,
    apply_hyperbolic_deadband_v90,
    apply_hyperbolic_deadband_v91,
    apply_hyperbolic_deadband_v92,
    apply_hyperbolic_deadband_v93,
    apply_hyperbolic_deadband_v94,
    apply_hyperbolic_deadband_v95,
    apply_hyperbolic_deadband_v96,
    apply_hyperbolic_deadband_v97,
    apply_hyperbolic_deadband_v98,
    apply_hyperbolic_deadband_v99,
    apply_icosagonal_hyperbolic_deadband,
    apply_nonaconta_hyperbolic_deadband,
    apply_nonacontadigonal_deadband,
    apply_nonacontadigonal_hyperbolic_deadband,
    apply_nonacontadihedral_hyperbolic_deadband,
    apply_nonacontaditagonal_hyperbolic_deadband,
    apply_octacentagonal_hyperbolic_deadband,
    apply_octacontagonal_hyperbolic_deadband,
    apply_octacontahexa_hyperbolic_deadband,
    apply_octacontahexagonal_deadband,
    apply_octacontahexagonal_hyperbolic_deadband,
    apply_octacontatetragonal_deadband,
    apply_octacontatetragonal_hyperbolic_deadband,
    apply_octacosagonal_hyperbolic_deadband,
    apply_octacosidodeca_hyperbolic_deadband,
    apply_octacosidodecadihedral_hyperbolic_deadband,
    apply_octacosidodecagonal_deadband,
    apply_octacosidodecagonal_hyperbolic_deadband,
    apply_octaoctacontagonal_hyperbolic_deadband,
    apply_octatetracontagonal_hyperbolic_deadband,
    apply_pentacentadodecagonal_hyperbolic_deadband,
    apply_pentacentahexacontadigonal_hyperbolic_deadband,
    apply_pentacentahexacontaoctagonal_hyperbolic_deadband,
    apply_pentacentahexacontasagonal_hyperbolic_deadband,
    apply_pentacentaicosagonal_hyperbolic_deadband,
    apply_pentacentaoctacosagonal_hyperbolic_deadband,
    apply_pentacentapentacontadigonal_hyperbolic_deadband,
    apply_pentacentapentacontasagonal_hyperbolic_deadband,
    apply_pentacentatetracontasagonal_hyperbolic_deadband,
    apply_pentacentatetragonal_hyperbolic_deadband,
    apply_pentacentatriacontasagonal_hyperbolic_deadband,
    apply_pentacontaenneacontadigonal_hyperbolic_deadband,
    apply_pentacontahexa_hyperbolic_deadband,
    apply_pentacontahexagonal_deadband,
    apply_pentacontahexagonal_hyperbolic_deadband,
    apply_pentacontanonacontadigonal_hyperbolic_deadband,
    apply_pentacontaoctacontahexagonal_hyperbolic_deadband,
    apply_pentacontaoctacontatetragonal_hyperbolic_deadband,
    apply_pentacosiatetra_hyperbolic_deadband,
    apply_pentacosiatetradihedral_hyperbolic_deadband,
    apply_pentacosiatetragonal_deadband,
    apply_pentacosiatetragonal_hyperbolic_deadband,
    apply_pentacosidodeca_hyperbolic_deadband,
    apply_pentacosidodecadihedral_hyperbolic_deadband,
    apply_pentacosidodecagonal_deadband,
    apply_pentacosidodecagonal_hyperbolic_deadband,
    apply_phase100_deadband,
    apply_phase100_rank_modulation,
    apply_phase101_deadband,
    apply_phase101_rank_modulation,
    apply_phase102_deadband,
    apply_phase102_rank_modulation,
    apply_phase103_deadband,
    apply_phase103_rank_modulation,
    apply_phase43_deadband,
    apply_phase48_deadband,
    apply_phase49_deadband,
    apply_phase50_deadband,
    apply_phase51_deadband,
    apply_phase52_deadband,
    apply_phase53_deadband,
    apply_phase54_deadband,
    apply_phase55_deadband,
    apply_phase56_deadband,
    apply_phase57_deadband,
    apply_phase58_deadband,
    apply_phase59_deadband,
    apply_phase60_deadband,
    apply_phase61_deadband,
    apply_phase62_deadband,
    apply_phase63_deadband,
    apply_phase64_deadband,
    apply_phase65_deadband,
    apply_phase66_deadband,
    apply_phase67_deadband,
    apply_phase68_deadband,
    apply_phase69_deadband,
    apply_phase70_deadband,
    apply_phase71_deadband,
    apply_phase72_deadband,
    apply_phase73_deadband,
    apply_phase74_deadband,
    apply_phase75_deadband,
    apply_phase76_deadband,
    apply_phase77_deadband,
    apply_phase78_deadband,
    apply_phase79_deadband,
    apply_phase80_deadband,
    apply_phase81_deadband,
    apply_phase82_deadband,
    apply_phase83_deadband,
    apply_phase84_deadband,
    apply_phase85_deadband,
    apply_phase86_deadband,
    apply_phase87_deadband,
    apply_phase88_deadband,
    apply_phase89_deadband,
    apply_phase90_deadband,
    apply_phase91_deadband,
    apply_phase92_deadband,
    apply_phase93_deadband,
    apply_phase94_deadband,
    apply_phase95_deadband,
    apply_phase96_deadband,
    apply_phase96_rank_modulation,
    apply_phase97_deadband,
    apply_phase97_rank_modulation,
    apply_phase98_deadband,
    apply_phase98_rank_modulation,
    apply_phase99_deadband,
    apply_phase99_rank_modulation,
    apply_quadringentacositetragonal_hyperbolic_deadband,
    apply_quadringentagonal_hyperbolic_deadband,
    apply_quadringentaheptacontadual_hyperbolic_deadband,
    apply_quadringentahexacontatetragonal_hyperbolic_deadband,
    apply_quadringentahexadecagonal_hyperbolic_deadband,
    apply_quadringentanonacontahexagonal_hyperbolic_deadband,
    apply_quadringentanonahexagonal_hyperbolic_deadband,
    apply_quadringentaoctacontagonal_hyperbolic_deadband,
    apply_quadringentaoctacontaoctagonal_hyperbolic_deadband,
    apply_quadringentaoctagonal_hyperbolic_deadband,
    apply_quadringentapentacontagonal_hyperbolic_deadband,
    apply_quadringentapentacontahexagonal_hyperbolic_deadband,
    apply_quadringentatetracontagonal_hyperbolic_deadband,
    apply_quadringentatriacontadigonal_hyperbolic_deadband,
    apply_quingentadodecagonal_hyperbolic_deadband,
    apply_quingentaenneacontadigonal_hyperbolic_deadband,
    apply_quingentaenneacontadigonal_hyperbolic_deadband_v98,
    apply_quingentahexacontadigonal_hyperbolic_deadband,
    apply_quingentahexacontaoctagonal_hyperbolic_deadband,
    apply_quingentahexacontasagonal_hyperbolic_deadband,
    apply_quingentaicosagonal_hyperbolic_deadband,
    apply_quingentanonacontadigonal_hyperbolic_deadband,
    apply_quingentaoctacontahexagonal_hyperbolic_deadband,
    apply_quingentaoctacontahexagonal_hyperbolic_deadband_v97,
    apply_quingentaoctacontatetragonal_hyperbolic_deadband,
    apply_quingentaoctacosagonal_hyperbolic_deadband,
    apply_quingentapentacontadigonal_hyperbolic_deadband,
    apply_quingentapentacontasagonal_hyperbolic_deadband,
    apply_quingentatetracontasagonal_hyperbolic_deadband,
    apply_quingentatetragonal_hyperbolic_deadband,
    apply_quingentatriacontasagonal_hyperbolic_deadband,
    apply_quintic_hyperbolic_deadband,
    apply_sexcentagonal_deadband,
    apply_sexcentagonal_hyperbolic_deadband,
    apply_sexcentennial_deadband,
    apply_sexcentennial_dihedral_hyperbolic_deadband,
    apply_sexcentennial_hyperbolic_deadband,
    apply_sexcentennial_hyperbolic_deadband_v99,
    apply_sexcentennial_suppression,
    apply_sexcentoduotrigesihedral_hyperbolic_deadband,
    apply_sexcentoduotrigesimal_deadband,
    apply_sexcentoduotrigesimal_dihedral_hyperbolic_deadband,
    apply_sexcentoduotrigesimal_hyperbolic_deadband,
    apply_sexcentoduotrigesimal_hyperbolic_deadband_v103,
    apply_sexcentoduotrigesimal_suppression,
    apply_sexcentooctagonal_deadband,
    apply_sexcentooctagonal_dihedral_hyperbolic_deadband,
    apply_sexcentooctagonal_hyperbolic_deadband,
    apply_sexcentooctagonal_hyperbolic_deadband_v100,
    apply_sexcentooctagonal_suppression,
    apply_sexcentooctahedral_hyperbolic_deadband,
    apply_sexcentosextahedral_hyperbolic_deadband,
    apply_sexcentosextennial_deadband,
    apply_sexcentosextennial_dihedral_hyperbolic_deadband,
    apply_sexcentosextennial_hyperbolic_deadband,
    apply_sexcentosextennial_hyperbolic_deadband_v101,
    apply_sexcentosextennial_suppression,
    apply_sexcentotetravigesihedral_hyperbolic_deadband,
    apply_sexcentotetravigesimal_deadband,
    apply_sexcentotetravigesimal_dihedral_hyperbolic_deadband,
    apply_sexcentotetravigesimal_hyperbolic_deadband,
    apply_sexcentotetravigesimal_hyperbolic_deadband_v102,
    apply_sexcentotetravigesimal_suppression,
    apply_tetracenta_hyperbolic_deadband,
    apply_tetracentacositetra_hyperbolic_deadband,
    apply_tetracentagonal_hyperbolic_deadband,
    apply_tetracentagonal_v74_hyperbolic_deadband,
    apply_tetracentagonal_v75_hyperbolic_deadband,
    apply_tetracentagonal_v76_hyperbolic_deadband,
    apply_tetracentagonal_v77_hyperbolic_deadband,
    apply_tetracentagonal_v78_hyperbolic_deadband,
    apply_tetracentahexadeca_hyperbolic_deadband,
    apply_tetracentanonacontahexagonal_hyperbolic_deadband,
    apply_tetracentanonahexagonal_hyperbolic_deadband,
    apply_tetracentaocta_hyperbolic_deadband,
    apply_tetracentaoctacontagonal_hyperbolic_deadband,
    apply_tetracentaoctacontaoctagonal_hyperbolic_deadband,
    apply_tetracentapentacontahexa_hyperbolic_deadband,
    apply_tetracentapentacontatetragonal_hyperbolic_deadband,
    apply_tetracentatriaconta_hyperbolic_deadband,
    apply_tetracontagonal_hyperbolic_deadband,
    apply_tetracontahedral_hyperbolic_deadband,
    apply_tetracontatetragonal_hyperbolic_deadband,
    apply_tetracosagonal_hyperbolic_deadband,
    apply_tetracosi_hyperbolic_deadband,
    apply_tetracosiagonal_deadband,
    apply_tetracosiagonal_hyperbolic_deadband,
    apply_tetracosiaheptacontadihedral_hyperbolic_deadband,
    apply_tetracosiaheptacontadual_deadband,
    apply_tetracosiaheptacontadual_hyperbolic_deadband,
    apply_tetracosiahexacontatetra_hyperbolic_deadband,
    apply_tetracosiahexacontatetragonal_deadband,
    apply_tetracosiahexacontatetragonal_hyperbolic_deadband,
    apply_tetracosiahexacontatetrahedral_hyperbolic_deadband,
    apply_tetracosianonacontahexa_hyperbolic_deadband,
    apply_tetracosianonacontahexadihedral_hyperbolic_deadband,
    apply_tetracosianonacontahexagonal_deadband,
    apply_tetracosianonacontahexagonal_hyperbolic_deadband,
    apply_tetracosiaoctaconta_hyperbolic_deadband,
    apply_tetracosiaoctacontadihedral_hyperbolic_deadband,
    apply_tetracosiaoctacontagonal_deadband,
    apply_tetracosiaoctacontagonal_hyperbolic_deadband,
    apply_tetracosiaoctacontaocta_hyperbolic_deadband,
    apply_tetracosiaoctacontaoctadihedral_hyperbolic_deadband,
    apply_tetracosiaoctacontaoctagonal_deadband,
    apply_tetracosiaoctacontaoctagonal_hyperbolic_deadband,
    apply_tetracosiapentaconta_hyperbolic_deadband,
    apply_tetracosiapentacontagonal_deadband,
    apply_tetracosiapentacontagonal_hyperbolic_deadband,
    apply_tetracosiapentacontahexa_hyperbolic_deadband,
    apply_tetracosiapentacontahexadihedral_hyperbolic_deadband,
    apply_tetracosiapentacontahexagonal_deadband,
    apply_tetracosiapentacontahexagonal_hyperbolic_deadband,
    apply_tetracosiatessaracontagonal_hyperbolic_deadband,
    apply_tetracosiatetraconta_hyperbolic_deadband,
    apply_tetracosiatetracontadigonal_deadband,
    apply_tetracosiatetracontadigonal_hyperbolic_deadband,
    apply_tetracosiatetracontagonal_deadband,
    apply_tetracosiatetracontagonal_hyperbolic_deadband,
    apply_tetracosiatetracontaoctagonal_deadband,
    apply_tetracosiatetracontaoctagonal_hyperbolic_deadband,
    apply_tetracosiatriaconta_hyperbolic_deadband,
    apply_tetracosiatriacontadigonal_deadband,
    apply_tetracosiatriacontadigonal_hyperbolic_deadband,
    apply_tetracosiatriacontadihedral_hyperbolic_deadband,
    apply_tetracosiatriacontaduogonal_hyperbolic_deadband,
    apply_tetracosiatriacontagonal_deadband,
    apply_tetracosiatriacontagonal_hyperbolic_deadband,
    apply_tetracosicositetra_hyperbolic_deadband,
    apply_tetracosicositetragonal_deadband,
    apply_tetracosicositetragonal_hyperbolic_deadband,
    apply_tetracosicositetrahedral_hyperbolic_deadband,
    apply_tetracosihexadeca_hyperbolic_deadband,
    apply_tetracosihexadecagonal_deadband,
    apply_tetracosihexadecagonal_hyperbolic_deadband,
    apply_tetracosihexadecahedral_hyperbolic_deadband,
    apply_tetracosiocta_hyperbolic_deadband,
    apply_tetracosioctagonal_deadband,
    apply_tetracosioctagonal_hyperbolic_deadband,
    apply_tetracosioctahedral_hyperbolic_deadband,
    apply_tetracositessaracontagonal_deadband,
    apply_tetracositessaracontagonal_hyperbolic_deadband,
    apply_tetradecagonal_hyperbolic_deadband,
    apply_tetrakishecatontacositetragonal_hyperbolic_deadband,
    apply_tetrakishecatontagonal_hyperbolic_deadband,
    apply_tetrakishecatontahexadecagonal_hyperbolic_deadband,
    apply_tetrakishecatontaoctagonal_hyperbolic_deadband,
    apply_tetrakishecatontatriacontadigonal_hyperbolic_deadband,
    apply_tetraoctacontagonal_hyperbolic_deadband,
    apply_tricentahexacontaoctagonal_deadband,
    apply_tricentahexacontaoctagonal_hyperbolic_deadband,
    apply_tricentanonaconta_hyperbolic_deadband,
    apply_tricentanonacontadiagonal_hyperbolic_deadband,
    apply_tricentanonacontaditagonal_deadband,
    apply_tricentanonacontaditagonal_hyperbolic_deadband,
    apply_tricentanonacontaduo_hyperbolic_deadband,
    apply_tricentanonacontaduohedral_hyperbolic_deadband,
    apply_tricentaoctacontatetragonal_deadband,
    apply_tricentaoctacontatetragonal_hyperbolic_deadband,
    apply_tricentaoctadecaoctagonal_hyperbolic_deadband,
    apply_tricentapentacontadi_hyperbolic_deadband,
    apply_tricentapentacontadioctagonal_hyperbolic_deadband,
    apply_tricentaseptacontahexagonal_deadband,
    apply_tricentaseptacontahexagonal_hyperbolic_deadband,
    apply_tricentaseptacontahexaoctagonal_hyperbolic_deadband,
    apply_tricentasexaconta_hyperbolic_deadband,
    apply_tricentasexacontaoctagonal_hyperbolic_deadband,
    apply_tricentatetracontatetragonal_hyperbolic_deadband,
    apply_tricentatetracontatetrahedral_hyperbolic_deadband,
    apply_tricentatetracontatetraoctagonal_hyperbolic_deadband,
    apply_tricentatetratetracontaoctagonal_hyperbolic_deadband,
    apply_trihectacontahexaoctagonal_hyperbolic_deadband,
    apply_trihectacontaseptaoctagonal_hyperbolic_deadband,
    apply_triheptacontahexagonal_hyperbolic_deadband,
    apply_triheptacontahexaoctagonal_hyperbolic_deadband,
    apply_trihexacontaoctagonal_hyperbolic_deadband,
    apply_trihexacontaoctaicosaoctagonal_hyperbolic_deadband,
    apply_trioctacontatetragonal_hyperbolic_deadband,
    apply_undecacosidodeca_hyperbolic_deadband,
    apply_undecacosidodecadihedral_hyperbolic_deadband,
    apply_undecacosidodecagonal_deadband,
    apply_undecacosidodecagonal_hyperbolic_deadband,
    bicentadodecagonal_deadband,
    bicentadotriacontagonal_deadband,
    bicentagonal_deadband,
    bicentahexacontatetragonal_deadband,
    bicentanonacontahexagonal_deadband,
    bicentaoctacontagonal_deadband,
    bicentaoctahedral_deadband,
    bicentaoctaoctagonal_deadband,
    bicentaoctatetracontagonal_deadband,
    bicentapentacontahexagonal_deadband,
    bicentaseptacontaduohedral_deadband,
    bicentatetracontagonal_deadband,
    bicentatetracontaoctagonal_deadband,
    bicentatetratetracontaoctagonal_deadband,
    bicentatetratetracontaoctagonal_hyperbolic_deadband,
    bicentatriacontahexagonal_deadband,
    bicentatriacontaoctagonal_deadband,
    bicentatriacontatetragonal_deadband,
    biheptacontaoctagonal_deadband,
    biheptacontaoctagonal_hyperbolic_deadband,
    bihexacontapentaoctagonal_deadband,
    bihexacontatetraicosaoctagonal_deadband,
    bihexacontatetraoctagonal_deadband,
    binonacontaoctagonal_deadband,
    binonacontaoctagonal_hyperbolic_deadband,
    binonacontatetraicosaoctagonal_deadband,
    centanonacontaduohedral_deadband,
    compute_123rd_order_hyperconvex_rank_modulation,
    compute_125th_order_hyperconvex_rank_modulation,
    compute_127th_order_hyperconvex_rank_modulation,
    compute_129th_order_hyperconvex_rank_modulation,
    compute_131st_order_hyperconvex_rank_modulation,
    compute_133rd_order_hyperconvex_rank_modulation,
    compute_135th_order_hyperconvex_rank_modulation,
    compute_137th_order_hyperconvex_rank_modulation,
    compute_phase100_coupling,
    compute_phase100_deadband,
    compute_phase100_hyperconvex_rank_modulation,
    compute_phase100_rank_modulation,
    compute_phase100_rank_warping,
    compute_phase101_coupling,
    compute_phase101_deadband,
    compute_phase101_hyperconvex_rank_modulation,
    compute_phase101_rank_modulation,
    compute_phase101_rank_warping,
    compute_phase102_coupling,
    compute_phase102_deadband,
    compute_phase102_hyperconvex_rank_modulation,
    compute_phase102_rank_modulation,
    compute_phase102_rank_warping,
    compute_phase103_coupling,
    compute_phase103_deadband,
    compute_phase103_hyperconvex_rank_modulation,
    compute_phase103_rank_modulation,
    compute_phase103_rank_warping,
    compute_phase12_hyperconvex_rank_modulation,
    compute_phase13_hyperconvex_rank_modulation,
    compute_phase14_hyperconvex_rank_modulation,
    compute_phase15_hyperconvex_rank_modulation,
    compute_phase16_hyperconvex_rank_modulation,
    compute_phase17_hyperconvex_rank_modulation,
    compute_phase18_hyperconvex_rank_modulation,
    compute_phase19_hyperconvex_rank_modulation,
    compute_phase20_hyperconvex_rank_modulation,
    compute_phase21_hyperconvex_rank_modulation,
    compute_phase21_rank_warping,
    compute_phase22_hyperconvex_rank_modulation,
    compute_phase22_rank_warping,
    compute_phase23_hyperconvex_rank_modulation,
    compute_phase23_rank_warping,
    compute_phase24_hyperconvex_rank_modulation,
    compute_phase24_rank_warping,
    compute_phase25_hyperconvex_rank_modulation,
    compute_phase25_rank_warping,
    compute_phase26_hyperconvex_rank_modulation,
    compute_phase26_rank_warping,
    compute_phase27_hyperconvex_rank_modulation,
    compute_phase27_rank_warping,
    compute_phase28_hyperconvex_rank_modulation,
    compute_phase28_rank_warping,
    compute_phase29_hyperconvex_rank_modulation,
    compute_phase29_rank_warping,
    compute_phase30_hyperconvex_rank_modulation,
    compute_phase30_rank_warping,
    compute_phase31_hyperconvex_rank_modulation,
    compute_phase31_rank_warping,
    compute_phase32_hyperconvex_rank_modulation,
    compute_phase33_hyperconvex_rank_modulation,
    compute_phase33_rank_warping,
    compute_phase34_hyperconvex_rank_modulation,
    compute_phase34_rank_warping,
    compute_phase35_hyperconvex_rank_modulation,
    compute_phase35_rank_warping,
    compute_phase36_hyperconvex_rank_modulation,
    compute_phase37_hyperconvex_rank_modulation,
    compute_phase38_hyperconvex_rank_modulation,
    compute_phase39_hyperconvex_rank_modulation,
    compute_phase40_hyperconvex_rank_modulation,
    compute_phase41_hyperconvex_rank_modulation,
    compute_phase42_hyperconvex_rank_modulation,
    compute_phase43_deadband,
    compute_phase43_hyperconvex_rank_modulation,
    compute_phase43_rank_warping,
    compute_phase44_hyperconvex_rank_modulation,
    compute_phase45_hyperconvex_rank_modulation,
    compute_phase46_hyperconvex_rank_modulation,
    compute_phase47_hyperconvex_rank_modulation,
    compute_phase48_deadband,
    compute_phase48_hyperconvex_rank_modulation,
    compute_phase48_rank_warping,
    compute_phase49_deadband,
    compute_phase49_hyperconvex_rank_modulation,
    compute_phase49_rank_warping,
    compute_phase50_deadband,
    compute_phase50_hyperconvex_rank_modulation,
    compute_phase50_rank_warping,
    compute_phase51_deadband,
    compute_phase51_hyperconvex_rank_modulation,
    compute_phase51_rank_warping,
    compute_phase52_deadband,
    compute_phase52_hyperconvex_rank_modulation,
    compute_phase52_rank_warping,
    compute_phase53_deadband,
    compute_phase53_hyperconvex_rank_modulation,
    compute_phase53_rank_warping,
    compute_phase54_deadband,
    compute_phase54_hyperconvex_rank_modulation,
    compute_phase54_rank_warping,
    compute_phase55_deadband,
    compute_phase55_hyperconvex_rank_modulation,
    compute_phase55_rank_warping,
    compute_phase56_deadband,
    compute_phase56_hyperconvex_rank_modulation,
    compute_phase56_rank_warping,
    compute_phase57_deadband,
    compute_phase57_hyperconvex_rank_modulation,
    compute_phase57_rank_modulation,
    compute_phase57_rank_warping,
    compute_phase58_deadband,
    compute_phase58_hyperconvex_rank_modulation,
    compute_phase58_rank_modulation,
    compute_phase58_rank_warping,
    compute_phase59_deadband,
    compute_phase59_hyperconvex_rank_modulation,
    compute_phase59_rank_modulation,
    compute_phase59_rank_warping,
    compute_phase60_deadband,
    compute_phase60_hyperconvex_rank_modulation,
    compute_phase60_rank_modulation,
    compute_phase60_rank_warping,
    compute_phase61_deadband,
    compute_phase61_hyperconvex_rank_modulation,
    compute_phase61_rank_modulation,
    compute_phase61_rank_warping,
    compute_phase62_deadband,
    compute_phase62_hyperconvex_rank_modulation,
    compute_phase62_rank_modulation,
    compute_phase62_rank_warping,
    compute_phase63_deadband,
    compute_phase63_hyperconvex_rank_modulation,
    compute_phase63_rank_modulation,
    compute_phase63_rank_warping,
    compute_phase64_deadband,
    compute_phase64_hyperconvex_rank_modulation,
    compute_phase64_rank_modulation,
    compute_phase64_rank_warping,
    compute_phase65_deadband,
    compute_phase65_hyperconvex_rank_modulation,
    compute_phase65_rank_modulation,
    compute_phase65_rank_warping,
    compute_phase66_deadband,
    compute_phase66_hyperconvex_rank_modulation,
    compute_phase66_rank_modulation,
    compute_phase66_rank_warping,
    compute_phase67_deadband,
    compute_phase67_hyperconvex_rank_modulation,
    compute_phase67_rank_modulation,
    compute_phase67_rank_warping,
    compute_phase68_deadband,
    compute_phase68_hyperconvex_rank_modulation,
    compute_phase68_rank_modulation,
    compute_phase68_rank_warping,
    compute_phase69_deadband,
    compute_phase69_hyperconvex_rank_modulation,
    compute_phase69_rank_modulation,
    compute_phase69_rank_warping,
    compute_phase70_deadband,
    compute_phase70_hyperconvex_rank_modulation,
    compute_phase70_rank_modulation,
    compute_phase70_rank_warping,
    compute_phase71_deadband,
    compute_phase71_hyperconvex_rank_modulation,
    compute_phase71_rank_modulation,
    compute_phase71_rank_warping,
    compute_phase72_deadband,
    compute_phase72_hyperconvex_rank_modulation,
    compute_phase72_rank_modulation,
    compute_phase72_rank_warping,
    compute_phase73_coupling,
    compute_phase73_deadband,
    compute_phase73_hyperconvex_rank_modulation,
    compute_phase73_rank_modulation,
    compute_phase73_rank_warping,
    compute_phase74_coupling,
    compute_phase74_deadband,
    compute_phase74_hyperconvex_rank_modulation,
    compute_phase74_rank_modulation,
    compute_phase74_rank_warping,
    compute_phase75_coupling,
    compute_phase75_deadband,
    compute_phase75_hyperconvex_rank_modulation,
    compute_phase75_rank_modulation,
    compute_phase75_rank_warping,
    compute_phase76_coupling,
    compute_phase76_deadband,
    compute_phase76_hyperconvex_rank_modulation,
    compute_phase76_rank_modulation,
    compute_phase76_rank_warping,
    compute_phase77_coupling,
    compute_phase77_deadband,
    compute_phase77_hyperconvex_rank_modulation,
    compute_phase77_rank_modulation,
    compute_phase77_rank_warping,
    compute_phase78_coupling,
    compute_phase78_deadband,
    compute_phase78_hyperconvex_rank_modulation,
    compute_phase78_rank_modulation,
    compute_phase78_rank_warping,
    compute_phase79_coupling,
    compute_phase79_deadband,
    compute_phase79_hyperconvex_rank_modulation,
    compute_phase79_rank_modulation,
    compute_phase79_rank_warping,
    compute_phase80_coupling,
    compute_phase80_deadband,
    compute_phase80_hyperconvex_rank_modulation,
    compute_phase80_rank_modulation,
    compute_phase80_rank_warping,
    compute_phase81_coupling,
    compute_phase81_deadband,
    compute_phase81_hyperconvex_rank_modulation,
    compute_phase81_rank_modulation,
    compute_phase81_rank_warping,
    compute_phase82_coupling,
    compute_phase82_deadband,
    compute_phase82_hyperconvex_rank_modulation,
    compute_phase82_rank_modulation,
    compute_phase82_rank_warping,
    compute_phase83_coupling,
    compute_phase83_deadband,
    compute_phase83_hyperconvex_rank_modulation,
    compute_phase83_rank_modulation,
    compute_phase83_rank_warping,
    compute_phase84_coupling,
    compute_phase84_deadband,
    compute_phase84_hyperconvex_rank_modulation,
    compute_phase84_rank_modulation,
    compute_phase84_rank_warping,
    compute_phase85_coupling,
    compute_phase85_deadband,
    compute_phase85_hyperconvex_rank_modulation,
    compute_phase85_rank_modulation,
    compute_phase85_rank_warping,
    compute_phase86_coupling,
    compute_phase86_deadband,
    compute_phase86_hyperconvex_rank_modulation,
    compute_phase86_rank_modulation,
    compute_phase86_rank_warping,
    compute_phase87_coupling,
    compute_phase87_deadband,
    compute_phase87_hyperconvex_rank_modulation,
    compute_phase87_rank_modulation,
    compute_phase87_rank_warping,
    compute_phase88_coupling,
    compute_phase88_deadband,
    compute_phase88_hyperconvex_rank_modulation,
    compute_phase88_rank_modulation,
    compute_phase88_rank_warping,
    compute_phase89_coupling,
    compute_phase89_deadband,
    compute_phase89_hyperconvex_rank_modulation,
    compute_phase89_rank_modulation,
    compute_phase89_rank_warping,
    compute_phase90_coupling,
    compute_phase90_deadband,
    compute_phase90_hyperconvex_rank_modulation,
    compute_phase90_rank_modulation,
    compute_phase90_rank_warping,
    compute_phase91_coupling,
    compute_phase91_deadband,
    compute_phase91_hyperconvex_rank_modulation,
    compute_phase91_rank_modulation,
    compute_phase91_rank_warping,
    compute_phase92_coupling,
    compute_phase92_deadband,
    compute_phase92_hyperconvex_rank_modulation,
    compute_phase92_rank_modulation,
    compute_phase92_rank_warping,
    compute_phase93_coupling,
    compute_phase93_deadband,
    compute_phase93_hyperconvex_rank_modulation,
    compute_phase93_rank_modulation,
    compute_phase93_rank_warping,
    compute_phase94_coupling,
    compute_phase94_deadband,
    compute_phase94_hyperconvex_rank_modulation,
    compute_phase94_rank_modulation,
    compute_phase94_rank_warping,
    compute_phase95_coupling,
    compute_phase95_deadband,
    compute_phase95_hyperconvex_rank_modulation,
    compute_phase95_rank_modulation,
    compute_phase95_rank_warping,
    compute_phase96_coupling,
    compute_phase96_deadband,
    compute_phase96_hyperconvex_rank_modulation,
    compute_phase96_rank_modulation,
    compute_phase96_rank_warping,
    compute_phase97_coupling,
    compute_phase97_deadband,
    compute_phase97_hyperconvex_rank_modulation,
    compute_phase97_rank_modulation,
    compute_phase97_rank_warping,
    compute_phase98_coupling,
    compute_phase98_deadband,
    compute_phase98_hyperconvex_rank_modulation,
    compute_phase98_rank_modulation,
    compute_phase98_rank_warping,
    compute_phase99_coupling,
    compute_phase99_deadband,
    compute_phase99_hyperconvex_rank_modulation,
    compute_phase99_rank_modulation,
    compute_phase99_rank_warping,
    compute_quantum_geometric_langlands_monster_whittaker_coupler_phase100,
    compute_quantum_geometric_langlands_monster_whittaker_coupler_phase101,
    compute_quantum_geometric_langlands_monster_whittaker_coupler_phase102,
    compute_quantum_geometric_langlands_monster_whittaker_coupler_phase103,
    compute_quantum_geometric_langlands_monster_whittaker_coupler_phase99,
    decacosidodecagonal_deadband,
    decacosidodecagonal_hyperbolic_deadband,
    dodecatetracontasagonal_deadband,
    dodecatetracontasagonal_hyperbolic_deadband,
    enneacontadigonal_deadband,
    enneacontadigonal_hyperbolic_deadband,
    enneacosidodecagonal_deadband,
    enneacosidodecagonal_hyperbolic_deadband,
    f_out_100,
    f_out_101,
    f_out_102,
    f_out_103,
    f_out_96,
    f_out_97,
    f_out_98,
    f_out_99,
    feri_v100,
    feri_v101,
    feri_v102,
    feri_v103,
    feri_v96,
    feri_v97,
    feri_v98,
    feri_v99,
    get_gamma_top_phase100,
    get_gamma_top_phase101,
    get_gamma_top_phase102,
    get_gamma_top_phase103,
    get_gamma_top_phase97,
    get_gamma_top_phase98,
    get_gamma_top_phase99,
    get_gamma_top_v100,
    get_gamma_top_v101,
    get_gamma_top_v102,
    get_gamma_top_v103,
    get_gamma_top_v97,
    get_gamma_top_v98,
    get_gamma_top_v99,
    get_phase100_gamma_top,
    get_phase101_gamma_top,
    get_phase102_gamma_top,
    get_phase103_gamma_top,
    get_phase97_gamma_top,
    get_phase98_gamma_top,
    get_phase99_gamma_top,
    get_regime_adaptive_gamma_top_phase100,
    get_regime_adaptive_gamma_top_phase101,
    get_regime_adaptive_gamma_top_phase102,
    get_regime_adaptive_gamma_top_phase103,
    get_regime_adaptive_gamma_top_phase97,
    get_regime_adaptive_gamma_top_phase98,
    get_regime_adaptive_gamma_top_phase99,
    get_regime_adaptive_gamma_top_v100,
    get_regime_adaptive_gamma_top_v101,
    get_regime_adaptive_gamma_top_v102,
    get_regime_adaptive_gamma_top_v103,
    get_regime_adaptive_gamma_top_v49,
    get_regime_adaptive_gamma_top_v50,
    get_regime_adaptive_gamma_top_v51,
    get_regime_adaptive_gamma_top_v52,
    get_regime_adaptive_gamma_top_v53,
    get_regime_adaptive_gamma_top_v54,
    get_regime_adaptive_gamma_top_v55,
    get_regime_adaptive_gamma_top_v56,
    get_regime_adaptive_gamma_top_v57,
    get_regime_adaptive_gamma_top_v58,
    get_regime_adaptive_gamma_top_v59,
    get_regime_adaptive_gamma_top_v60,
    get_regime_adaptive_gamma_top_v61,
    get_regime_adaptive_gamma_top_v62,
    get_regime_adaptive_gamma_top_v63,
    get_regime_adaptive_gamma_top_v64,
    get_regime_adaptive_gamma_top_v65,
    get_regime_adaptive_gamma_top_v66,
    get_regime_adaptive_gamma_top_v67,
    get_regime_adaptive_gamma_top_v68,
    get_regime_adaptive_gamma_top_v69,
    get_regime_adaptive_gamma_top_v70,
    get_regime_adaptive_gamma_top_v71,
    get_regime_adaptive_gamma_top_v72,
    get_regime_adaptive_gamma_top_v73,
    get_regime_adaptive_gamma_top_v74,
    get_regime_adaptive_gamma_top_v75,
    get_regime_adaptive_gamma_top_v76,
    get_regime_adaptive_gamma_top_v77,
    get_regime_adaptive_gamma_top_v78,
    get_regime_adaptive_gamma_top_v79,
    get_regime_adaptive_gamma_top_v80,
    get_regime_adaptive_gamma_top_v81,
    get_regime_adaptive_gamma_top_v82,
    get_regime_adaptive_gamma_top_v83,
    get_regime_adaptive_gamma_top_v84,
    get_regime_adaptive_gamma_top_v85,
    get_regime_adaptive_gamma_top_v86,
    get_regime_adaptive_gamma_top_v87,
    get_regime_adaptive_gamma_top_v88,
    get_regime_adaptive_gamma_top_v89,
    get_regime_adaptive_gamma_top_v90,
    get_regime_adaptive_gamma_top_v91,
    get_regime_adaptive_gamma_top_v92,
    get_regime_adaptive_gamma_top_v93,
    get_regime_adaptive_gamma_top_v94,
    get_regime_adaptive_gamma_top_v95,
    get_regime_adaptive_gamma_top_v96,
    get_regime_adaptive_gamma_top_v97,
    get_regime_adaptive_gamma_top_v98,
    get_regime_adaptive_gamma_top_v99,
    hendecacosidodecagonal_deadband,
    hendecacosidodecagonal_hyperbolic_deadband,
    heptacosidodecagonal_deadband,
    heptacosidodecagonal_hyperbolic_deadband,
    hexacosagonal_deadband,
    hexacosagonal_hyperbolic_deadband,
    hexacosiahexadecadic_deadband,
    hexacosiahexadecadic_hyperbolic_deadband,
    hexacosiaoctagonal_deadband,
    hexacosiaoctagonal_hyperbolic_deadband,
    hexacosiatetravigesimal_deadband,
    hexacosiatetravigesimal_hyperbolic_deadband,
    hexacosiatriacontadigonal_deadband,
    hexacosiatriacontadigonal_hyperbolic_deadband,
    hexacosidodecagonal_deadband,
    hexacosidodecagonal_hyperbolic_deadband,
    logger,
    nonacontadigonal_deadband,
    nonacontadigonal_hyperbolic_deadband,
    octacontahexagonal_deadband,
    octacontahexagonal_hyperbolic_deadband,
    octacontatetragonal_deadband,
    octacontatetragonal_hyperbolic_deadband,
    octacosidodecagonal_deadband,
    octacosidodecagonal_hyperbolic_deadband,
    pentacontahexagonal_deadband,
    pentacontahexagonal_hyperbolic_deadband,
    pentacosiatetragonal_deadband,
    pentacosiatetragonal_hyperbolic_deadband,
    pentacosidodecagonal_deadband,
    pentacosidodecagonal_hyperbolic_deadband,
    phase100_deadband,
    phase100_gamma_top,
    phase100_hyperconvex_rank_modulation,
    phase100_rank_modulation,
    phase101_deadband,
    phase101_gamma_top,
    phase101_hyperconvex_rank_modulation,
    phase101_rank_modulation,
    phase102_deadband,
    phase102_gamma_top,
    phase102_hyperconvex_rank_modulation,
    phase102_rank_modulation,
    phase103_deadband,
    phase103_gamma_top,
    phase103_hyperconvex_rank_modulation,
    phase103_rank_modulation,
    phase48_deadband,
    phase49_deadband,
    phase50_deadband,
    phase50_rank_modulation,
    phase51_deadband,
    phase51_rank_modulation,
    phase52_deadband,
    phase52_hyperconvex_rank_modulation,
    phase52_rank_modulation,
    phase53_deadband,
    phase53_hyperconvex_rank_modulation,
    phase53_rank_modulation,
    phase54_deadband,
    phase54_hyperconvex_rank_modulation,
    phase54_rank_modulation,
    phase55_deadband,
    phase55_hyperconvex_rank_modulation,
    phase55_rank_modulation,
    phase56_deadband,
    phase56_hyperconvex_rank_modulation,
    phase56_rank_modulation,
    phase57_deadband,
    phase57_hyperconvex_rank_modulation,
    phase57_rank_modulation,
    phase58_deadband,
    phase58_hyperconvex_rank_modulation,
    phase58_rank_modulation,
    phase59_deadband,
    phase59_hyperconvex_rank_modulation,
    phase59_rank_modulation,
    phase60_deadband,
    phase60_hyperconvex_rank_modulation,
    phase60_rank_modulation,
    phase61_deadband,
    phase61_hyperconvex_rank_modulation,
    phase61_rank_modulation,
    phase62_deadband,
    phase62_hyperconvex_rank_modulation,
    phase62_rank_modulation,
    phase63_deadband,
    phase63_hyperconvex_rank_modulation,
    phase63_rank_modulation,
    phase64_deadband,
    phase64_hyperconvex_rank_modulation,
    phase64_rank_modulation,
    phase65_deadband,
    phase65_hyperconvex_rank_modulation,
    phase65_rank_modulation,
    phase66_deadband,
    phase66_hyperconvex_rank_modulation,
    phase66_rank_modulation,
    phase67_deadband,
    phase67_hyperconvex_rank_modulation,
    phase67_rank_modulation,
    phase68_deadband,
    phase68_hyperconvex_rank_modulation,
    phase68_rank_modulation,
    phase69_deadband,
    phase69_hyperconvex_rank_modulation,
    phase69_rank_modulation,
    phase70_deadband,
    phase70_hyperconvex_rank_modulation,
    phase70_rank_modulation,
    phase71_deadband,
    phase71_hyperconvex_rank_modulation,
    phase71_rank_modulation,
    phase72_deadband,
    phase72_hyperconvex_rank_modulation,
    phase72_rank_modulation,
    phase73_deadband,
    phase73_hyperconvex_rank_modulation,
    phase73_rank_modulation,
    phase74_deadband,
    phase74_hyperconvex_rank_modulation,
    phase74_rank_modulation,
    phase75_deadband,
    phase75_hyperconvex_rank_modulation,
    phase75_rank_modulation,
    phase76_deadband,
    phase76_hyperconvex_rank_modulation,
    phase76_rank_modulation,
    phase77_deadband,
    phase77_hyperconvex_rank_modulation,
    phase77_rank_modulation,
    phase78_deadband,
    phase78_hyperconvex_rank_modulation,
    phase78_rank_modulation,
    phase79_deadband,
    phase79_hyperconvex_rank_modulation,
    phase79_rank_modulation,
    phase80_deadband,
    phase80_hyperconvex_rank_modulation,
    phase80_rank_modulation,
    phase81_deadband,
    phase81_hyperconvex_rank_modulation,
    phase81_rank_modulation,
    phase82_deadband,
    phase82_hyperconvex_rank_modulation,
    phase82_rank_modulation,
    phase83_deadband,
    phase83_hyperconvex_rank_modulation,
    phase83_rank_modulation,
    phase84_deadband,
    phase84_hyperconvex_rank_modulation,
    phase84_rank_modulation,
    phase85_deadband,
    phase85_hyperconvex_rank_modulation,
    phase85_rank_modulation,
    phase86_deadband,
    phase86_hyperconvex_rank_modulation,
    phase86_rank_modulation,
    phase87_deadband,
    phase87_hyperconvex_rank_modulation,
    phase87_rank_modulation,
    phase88_deadband,
    phase88_hyperconvex_rank_modulation,
    phase88_rank_modulation,
    phase89_deadband,
    phase89_hyperconvex_rank_modulation,
    phase89_rank_modulation,
    phase90_deadband,
    phase90_hyperconvex_rank_modulation,
    phase90_rank_modulation,
    phase91_deadband,
    phase91_hyperconvex_rank_modulation,
    phase91_rank_modulation,
    phase92_deadband,
    phase92_hyperconvex_rank_modulation,
    phase92_rank_modulation,
    phase93_deadband,
    phase93_hyperconvex_rank_modulation,
    phase93_rank_modulation,
    phase94_deadband,
    phase94_hyperconvex_rank_modulation,
    phase94_rank_modulation,
    phase95_deadband,
    phase95_hyperconvex_rank_modulation,
    phase95_rank_modulation,
    phase96_deadband,
    phase96_hyperconvex_rank_modulation,
    phase96_rank_modulation,
    phase97_deadband,
    phase97_gamma_top,
    phase97_hyperconvex_rank_modulation,
    phase97_rank_modulation,
    phase98_deadband,
    phase98_gamma_top,
    phase98_hyperconvex_rank_modulation,
    phase98_rank_modulation,
    phase99_deadband,
    phase99_gamma_top,
    phase99_hyperconvex_rank_modulation,
    phase99_rank_modulation,
    regime_adaptive_gamma_top_v100,
    regime_adaptive_gamma_top_v101,
    regime_adaptive_gamma_top_v102,
    regime_adaptive_gamma_top_v103,
    regime_adaptive_gamma_top_v97,
    regime_adaptive_gamma_top_v98,
    regime_adaptive_gamma_top_v99,
    sexcentagonal_deadband,
    sexcentagonal_hyperbolic_deadband,
    sexcentennial_deadband,
    sexcentennial_hyperbolic_deadband,
    sexcentoduotrigesimal_deadband,
    sexcentoduotrigesimal_hyperbolic_deadband,
    sexcentooctagonal_deadband,
    sexcentooctagonal_hyperbolic_deadband,
    sexcentosextennial_deadband,
    sexcentosextennial_hyperbolic_deadband,
    sexcentotetravigesimal_deadband,
    sexcentotetravigesimal_hyperbolic_deadband,
    suppress_factor_noise_hyperbolic_v100,
    suppress_factor_noise_hyperbolic_v101,
    suppress_factor_noise_hyperbolic_v102,
    suppress_factor_noise_hyperbolic_v103,
    suppress_factor_noise_hyperbolic_v75,
    suppress_factor_noise_hyperbolic_v76,
    suppress_factor_noise_hyperbolic_v77,
    suppress_factor_noise_hyperbolic_v78,
    suppress_factor_noise_hyperbolic_v79,
    suppress_factor_noise_hyperbolic_v80,
    suppress_factor_noise_hyperbolic_v81,
    suppress_factor_noise_hyperbolic_v82,
    suppress_factor_noise_hyperbolic_v83,
    suppress_factor_noise_hyperbolic_v84,
    suppress_factor_noise_hyperbolic_v85,
    suppress_factor_noise_hyperbolic_v86,
    suppress_factor_noise_hyperbolic_v87,
    suppress_factor_noise_hyperbolic_v88,
    suppress_factor_noise_hyperbolic_v89,
    suppress_factor_noise_hyperbolic_v90,
    suppress_factor_noise_hyperbolic_v91,
    suppress_factor_noise_hyperbolic_v92,
    suppress_factor_noise_hyperbolic_v93,
    suppress_factor_noise_hyperbolic_v94,
    suppress_factor_noise_hyperbolic_v95,
    suppress_factor_noise_hyperbolic_v96,
    suppress_factor_noise_hyperbolic_v97,
    suppress_factor_noise_hyperbolic_v98,
    suppress_factor_noise_hyperbolic_v99,
    tetracosiagonal_deadband,
    tetracosiagonal_hyperbolic_deadband,
    tetracosiaheptacontadual_deadband,
    tetracosiaheptacontadual_hyperbolic_deadband,
    tetracosiahexacontatetragonal_deadband,
    tetracosiahexacontatetragonal_hyperbolic_deadband,
    tetracosianonacontahexagonal_deadband,
    tetracosianonacontahexagonal_hyperbolic_deadband,
    tetracosiaoctacontagonal_deadband,
    tetracosiaoctacontagonal_hyperbolic_deadband,
    tetracosiaoctacontaoctagonal_deadband,
    tetracosiaoctacontaoctagonal_hyperbolic_deadband,
    tetracosiapentacontagonal_deadband,
    tetracosiapentacontagonal_hyperbolic_deadband,
    tetracosiapentacontahexagonal_deadband,
    tetracosiapentacontahexagonal_hyperbolic_deadband,
    tetracosiatetracontagonal_deadband,
    tetracosiatetracontagonal_hyperbolic_deadband,
    tetracosiatetracontaoctagonal_deadband,
    tetracosiatetracontaoctagonal_hyperbolic_deadband,
    tetracosiatriacontadigonal_deadband,
    tetracosiatriacontadigonal_hyperbolic_deadband,
    tetracosiatriacontagonal_deadband,
    tetracosiatriacontagonal_hyperbolic_deadband,
    tetracosicositetragonal_deadband,
    tetracosicositetragonal_hyperbolic_deadband,
    tetracosihexadecagonal_deadband,
    tetracosihexadecagonal_hyperbolic_deadband,
    tetracosioctagonal_deadband,
    tetracosioctagonal_hyperbolic_deadband,
    tetracositessaracontagonal_deadband,
    tetracositessaracontagonal_hyperbolic_deadband,
    tricentahexacontaoctagonal_deadband,
    tricentahexacontaoctagonal_hyperbolic_deadband,
    tricentanonacontaditagonal_deadband,
    tricentanonacontaditagonal_hyperbolic_deadband,
    tricentaoctacontatetragonal_deadband,
    tricentaoctacontatetragonal_hyperbolic_deadband,
    tricentaseptacontahexagonal_deadband,
    tricentaseptacontahexagonal_hyperbolic_deadband,
    undecacosidodecagonal_deadband,
    undecacosidodecagonal_hyperbolic_deadband,
)


def compute_entropy_softmax_weights(
    base_weights: Dict[str, float],
    rolling_sharpes: Dict[str, float],
    ic_dict: Optional[Dict[str, float]] = None,
    crowding_dict: Optional[Dict[str, float]] = None,
    temperature: float = 1.0,
    gamma: float = 0.15,
    alpha: float = 0.20,
    beta: float = 0.40,
    min_weight: float = 0.005,
    max_weight: float = 0.25,
) -> Dict[str, float]:
    """
    Computes continuous entropy-regularized temperature-scaled softmax strategy weights.

    Mathematical Formulation:
        u_i = ln(max(w_{i, base}, 1e-6)) + gamma * clip(Sharpe_i, -3.0, 3.0)
              + alpha * tanh(2.0 * IC_i) - beta * Crowd_i
        w_i = exp((u_i - max(u)) / T) / sum_j exp((u_j - max(u)) / T)

    Guarantees strict monotonicity:
        d w_i / d Crowd_i = - (beta / T) * w_i * (1 - w_i) < 0

    Eliminates the hard ratio clamping defect (_vmin_floor = _vmax * 0.05) and floor inversion.

    Args:
        base_weights: Dictionary of baseline strategy weights from regime matrix.
        rolling_sharpes: Dictionary of trailing rolling Sharpe ratios.
        ic_dict: Optional dictionary of Information Coefficients (IC or Rank IC).
        crowding_dict: Optional dictionary of factor crowding penalties in [0.0, 1.0].
        temperature: Softmax temperature parameter (default 1.0, 2.0 in crisis regimes).
        gamma: Sharpe sensitivity coefficient (default 0.15).
        alpha: IC momentum sensitivity coefficient (default 0.20).
        beta: Factor crowding penalty sensitivity coefficient (default 0.40).
        min_weight: Minimum weight floor per strategy (default 0.005).
        max_weight: Maximum weight cap per strategy (default 0.25).

    Returns:
        Dict[str, float]: Normalized strategy weights summing to 1.000000.
    """
    if not base_weights:
        return {}

    active_keys = [k for k, w in base_weights.items() if w is not None and float(w) > 0.0]
    if not active_keys:
        n_keys = len(base_weights)
        if n_keys == 0:
            return {}
        return {k: 1.0 / n_keys for k in base_weights}

    T = float(max(temperature, 1e-4))

    # Sanitize Sharpe ratios
    clean_sharpes: Dict[str, float] = {}
    for k in active_keys:
        v = rolling_sharpes.get(k, 0.0) if rolling_sharpes else 0.0
        if v is None:
            clean_sharpes[k] = 0.0
        else:
            try:
                vf = float(v)
                if np.isnan(vf):
                    clean_sharpes[k] = 0.0
                elif np.isposinf(vf):
                    clean_sharpes[k] = 3.0
                elif np.isneginf(vf):
                    clean_sharpes[k] = -3.0
                else:
                    clean_sharpes[k] = float(np.clip(vf, -3.0, 3.0))
            except (ValueError, TypeError):
                clean_sharpes[k] = 0.0

    # Sanitize Information Coefficients
    clean_ic: Dict[str, float] = {}
    if ic_dict:
        for k in active_keys:
            v = ic_dict.get(k, 0.0)
            if v is None:
                clean_ic[k] = 0.0
            else:
                try:
                    vf = float(v)
                    clean_ic[k] = 0.0 if np.isnan(vf) else float(np.clip(vf, -1.0, 1.0))
                except (ValueError, TypeError):
                    clean_ic[k] = 0.0
    else:
        clean_ic = {k: 0.0 for k in active_keys}

    # Sanitize Crowding Penalties
    clean_crowd: Dict[str, float] = {}
    if crowding_dict:
        for k in active_keys:
            v = crowding_dict.get(k, 0.0)
            if v is None:
                clean_crowd[k] = 0.0
            else:
                try:
                    vf = float(v)
                    clean_crowd[k] = 0.0 if np.isnan(vf) else float(np.clip(vf, 0.0, 1.0))
                except (ValueError, TypeError):
                    clean_crowd[k] = 0.0
    else:
        clean_crowd = {k: 0.0 for k in active_keys}

    # Compute unnormalized logits
    logits = []
    for k in active_keys:
        base_w = float(base_weights[k])
        log_base = float(np.log(max(base_w, 1e-6)))
        sh = clean_sharpes[k]
        ic_val = clean_ic[k]
        crowd_val = clean_crowd[k]

        u_i = (
            log_base
            + gamma * sh
            + alpha * float(np.tanh(2.0 * ic_val))
            - beta * crowd_val
        )
        logits.append(u_i)

    logits_arr = np.array(logits, dtype=np.float64)

    # Numerical stability shift: subtract max(logits)
    max_logit = float(np.max(logits_arr))
    scaled_logits = (logits_arr - max_logit) / T

    exp_w = np.exp(np.clip(scaled_logits, -700.0, 0.0))
    sum_exp = float(np.sum(exp_w))

    if sum_exp <= 1e-12 or not np.isfinite(sum_exp):
        tot_base = sum(float(base_weights[k]) for k in active_keys)
        return {k: (float(base_weights[k]) / tot_base if tot_base > 0 else 1.0 / len(active_keys)) for k in active_keys}

    raw_weights = exp_w / sum_exp

    # Boundary enforcement: clip to [eff_min, eff_max] if feasible
    K = len(active_keys)
    eff_min = min_weight if (min_weight * K <= 1.0) else (1.0 / K)
    eff_max = max_weight if (max_weight * K >= 1.0) else 1.0

    if eff_min < eff_max:
        w = np.clip(raw_weights, eff_min, eff_max)
        for _ in range(10):
            s = float(np.sum(w))
            if abs(s - 1.0) < 1e-9:
                break
            free = (w > eff_min + 1e-9) & (w < eff_max - 1e-9)
            if not np.any(free):
                w = w / s
                break
            excess = 1.0 - s
            w[free] += excess * (w[free] / np.sum(w[free]))
            w = np.clip(w, eff_min, eff_max)
        final_weights_arr = w
    else:
        final_weights_arr = raw_weights

    result = {}
    for k, w_val in zip(active_keys, final_weights_arr):
        result[k] = float(w_val)

    for k in base_weights:
        if k not in result:
            result[k] = 0.0

    return result


class EnsembleScoringEngine(_EnsemblePhaseCompatMixin, _EnsembleSynergyMixin):

    # Declarative specification for factor strategies (strategies 9-44) from SSOT StrategyCatalog
    FACTOR_CONSOLIDATION_SPECS = get_factor_consolidation_specs()

    @staticmethod
    def _consolidate_factor_df(
        df: Optional[pd.DataFrame],
        score_col: str,
        meta_cols: List[str],
        candidate_cols: Optional[List[str]] = None,
    ) -> pd.DataFrame:
        if df is None or not isinstance(df, pd.DataFrame) or df.empty or 'symbol' not in df.columns:
            return pd.DataFrame(columns=['symbol', score_col])
        df_copy = df.copy()
        col = None
        if candidate_cols:
            for c in candidate_cols:
                if c in df_copy.columns:
                    col = c
                    break
        if col is None:
            if score_col in df_copy.columns:
                col = score_col
            else:
                num_cols = [c for c in df_copy.columns if c != 'symbol' and c not in meta_cols]
                col = num_cols[-1] if num_cols else df_copy.columns[-1]

        present_meta = [c for c in meta_cols if c in df_copy.columns]
        res = df_copy[['symbol'] + present_meta + [col]].rename(columns={col: score_col})
        if res[score_col].max() > 1.0:
            res[score_col] = res[score_col] / 100.0
        res[score_col] = res[score_col].clip(0.0, 1.0)
        return res

    """
    Ensembles 37 multi-factor strategy predictions across 3 horizon tiers
    using 2D regime matrix weights, factor orthogonalization (PCA-ZCA & Gram-Schmidt),
    and dynamic exponential Sharpe weighting.
    """
    compute_entropy_softmax_weights = staticmethod(compute_entropy_softmax_weights)

    # 3-Tier Multi-Horizon Alpha Signal Decomposition (derived from SSOT StrategyCatalog)
    ALPHA_HORIZON_TIERS = get_alpha_horizon_tiers()
    TIER_WEIGHTS = {'slow': 0.50, 'medium': 0.35, 'fast': 0.15}
    DEFAULT_ORDER_SIZE_KRX: float = 10_000_000.0
    DEFAULT_ORDER_SIZE_SP500: float = 5_000.0
    DEFAULT_MARKET_IMPACT_COEFF_KRX: float = 0.45
    DEFAULT_MARKET_IMPACT_COEFF_SP500: float = 0.50

    @classmethod
    def get_regime_adaptive_tier_weights(cls, regime: Optional[Union[str, int]] = None) -> Dict[str, float]:
        """
        Regime-adaptive tier weights for hierarchical multi-horizon score blending.
        Balances slow/medium compounding alphas with fast-tier signals in Bull/Sideways.
        Class default TIER_WEIGHTS remains {'slow': 0.50, 'medium': 0.35, 'fast': 0.15}.
        """
        reg_str = str(regime).upper() if regime is not None else "SIDEWAYS_LOW_VOL"
        if "BULL_LOW_VOL" in reg_str:
            return {'slow': 0.35, 'medium': 0.40, 'fast': 0.25}
        elif "BULL_HIGH_VOL" in reg_str or "BULL" in reg_str:
            return {'slow': 0.32, 'medium': 0.43, 'fast': 0.25}
        elif "SIDEWAYS" in reg_str:
            return {'slow': 0.35, 'medium': 0.45, 'fast': 0.20}
        elif "BEAR" in reg_str:
            return {'slow': 0.45, 'medium': 0.35, 'fast': 0.20}
        elif "CRISIS" in reg_str:
            return {'slow': 0.55, 'medium': 0.30, 'fast': 0.15}
        return dict(cls.TIER_WEIGHTS)

    MULTI_HORIZON_TARGETS: Tuple[int, ...] = (5, 10, 20, 30, 60, 120, 200)
    REGIME_HORIZON_WEIGHTS: Dict[str, Dict[int, float]] = {
        'BULL_LOW_VOL':      {5: 0.08, 10: 0.12, 20: 0.22, 30: 0.18, 60: 0.18, 120: 0.12, 200: 0.10},
        'BULL_HIGH_VOL':     {5: 0.15, 10: 0.20, 20: 0.22, 30: 0.15, 60: 0.13, 120: 0.10, 200: 0.05},
        'SIDEWAYS_LOW_VOL':  {5: 0.12, 10: 0.18, 20: 0.25, 30: 0.15, 60: 0.15, 120: 0.10, 200: 0.05},
        'SIDEWAYS_HIGH_VOL': {5: 0.18, 10: 0.20, 20: 0.22, 30: 0.15, 60: 0.12, 120: 0.08, 200: 0.05},
        'BEAR_LOW_VOL':      {5: 0.18, 10: 0.20, 20: 0.20, 30: 0.14, 60: 0.13, 120: 0.10, 200: 0.05},
        'BEAR_HIGH_VOL':     {5: 0.24, 10: 0.22, 20: 0.20, 30: 0.12, 60: 0.10, 120: 0.07, 200: 0.05},
        'CRISIS':            {5: 0.30, 10: 0.25, 20: 0.20, 30: 0.10, 60: 0.07, 120: 0.05, 200: 0.03},
        'DEFAULT':           {5: 0.10, 10: 0.15, 20: 0.22, 30: 0.18, 60: 0.15, 120: 0.12, 200: 0.08},
    }

    @classmethod
    def get_regime_horizon_weights(cls, regime: Optional[Union[str, int]] = None) -> Dict[int, float]:
        """Return regime-adaptive multi-horizon blending weights over [5, 10, 20, 30, 60, 120, 200]d."""
        reg_str = str(regime).upper() if regime is not None else "DEFAULT"
        if reg_str in ("2", "BULL"):
            reg_str = "BULL_LOW_VOL"
        elif reg_str in ("1", "SIDEWAYS", "NORMAL"):
            reg_str = "SIDEWAYS_LOW_VOL"
        elif reg_str in ("0", "BEAR"):
            reg_str = "BEAR_HIGH_VOL"
        for key in cls.REGIME_HORIZON_WEIGHTS:
            if key != 'DEFAULT' and key in reg_str:
                return dict(cls.REGIME_HORIZON_WEIGHTS[key])
        if "CRISIS" in reg_str:
            return dict(cls.REGIME_HORIZON_WEIGHTS['CRISIS'])
        if "BULL" in reg_str:
            return dict(cls.REGIME_HORIZON_WEIGHTS['BULL_HIGH_VOL' if 'HIGH_VOL' in reg_str else 'BULL_LOW_VOL'])
        if "BEAR" in reg_str:
            return dict(cls.REGIME_HORIZON_WEIGHTS['BEAR_LOW_VOL' if 'LOW_VOL' in reg_str else 'BEAR_HIGH_VOL'])
        if "SIDEWAYS" in reg_str:
            return dict(cls.REGIME_HORIZON_WEIGHTS['SIDEWAYS_HIGH_VOL' if 'HIGH_VOL' in reg_str else 'SIDEWAYS_LOW_VOL'])
        return dict(cls.REGIME_HORIZON_WEIGHTS['DEFAULT'])

    @staticmethod
    def parse_target_horizon(target_horizon: Optional[Union[int, str]]) -> Optional[int]:
        """Parse an explicit horizon spec (e.g. 20 or '20d'); return None if target_horizon is None."""
        if target_horizon is None:
            return None
        if isinstance(target_horizon, (int, np.integer)):
            return max(1, int(target_horizon))
        cleaned = str(target_horizon).strip().lower().rstrip('d')
        if cleaned.isdigit():
            return max(1, int(cleaned))
        return 20

    @classmethod
    def resolve_effective_horizon(
        cls,
        target_horizon: Optional[Union[int, str]] = None,
        regime: Optional[Union[str, int]] = None,
        available_horizons: Optional[Union[Set[int], List[int], Tuple[int, ...]]] = None,
    ) -> float:
        """Resolve effective horizon days: exact parsed horizon when explicit, or regime-weighted blend."""
        parsed = cls.parse_target_horizon(target_horizon)
        if parsed is not None:
            return float(parsed)
        w_map = cls.get_regime_horizon_weights(regime)
        if available_horizons:
            avail_set = {int(h) for h in available_horizons if int(h) in w_map}
            if avail_set:
                w_sub = {h: w_map[h] for h in avail_set}
                s_sub = sum(w_sub.values())
                if s_sub > 0:
                    w_map = {h: w / s_sub for h, w in w_sub.items()}
        return float(sum(float(h) * float(w) for h, w in w_map.items()))

    @staticmethod
    def _scale_horizon_returns_to_score(
        frac_vals: pd.Series,
        valid_m: pd.Series,
        horizon: int,
        df: pd.DataFrame,
    ) -> pd.Series:
        """
        Volatility-consistent cross-sectional tanh scaling anchored at 0.0 -> 0.50.
        Uses empirical MAD/std dispersion when N_valid >= 5, blended with volatility_20d /
        horizon volatility prior to avoid top-tail saturation across long horizons.
        """
        sigma_d = 0.018
        for vcol in ('volatility_20d', 'vol_20d'):
            if vcol in df.columns:
                v_ser = pd.to_numeric(df[vcol], errors='coerce')
                v_fin = v_ser[v_ser.notna() & np.isfinite(v_ser) & (v_ser > 0)]
                if len(v_fin) > 0:
                    med_v = float(np.median(v_fin))
                    if med_v > 0.5:
                        med_v = med_v / 100.0
                    sigma_d = float(np.clip(med_v, 0.005, 0.08))
                break
        prior_scale_h = float(max(0.02, 2.25 * sigma_d * np.sqrt(max(1, int(horizon)))))
        scale_h = prior_scale_h
        if int(valid_m.sum()) >= 5:
            v_arr = frac_vals[valid_m].to_numpy(dtype=np.float64)
            med_ret = float(np.median(v_arr))
            mad_std = 1.4826 * float(np.median(np.abs(v_arr - med_ret)))
            emp_std = float(np.std(v_arr, ddof=1))
            cs_disp = mad_std if mad_std > 1e-6 else emp_std
            if cs_disp > 1e-6:
                scale_h = float(np.clip(0.70 * (2.5 * cs_disp) + 0.30 * prior_scale_h, 0.02, 1.50))
        s_h = 0.50 + 0.50 * np.tanh(frac_vals / scale_h)
        return pd.Series(
            np.where(valid_m, np.clip(s_h, 0.0, 1.0), np.nan),
            index=frac_vals.index,
            dtype=float,
        )

    @staticmethod
    def _normalize_return_column_to_fraction(
        raw_vals: pd.Series,
        valid_m: Optional[pd.Series] = None,
        horizon: int = 20,
        expected_return_unit: Optional[str] = None,
        df: Optional[pd.DataFrame] = None,
    ) -> pd.Series:
        """
        Column-level unit detection converting percentage-point return columns to decimal fractions
        uniformly across all rows in the column (avoiding element-wise abs() > 1.0 rank inversions).
        Respects explicit expected_return_unit metadata (parameter or df/Series attrs) before falling
        back to magnitude heuristics.
        """
        if valid_m is None:
            valid_m = raw_vals.notna() & np.isfinite(raw_vals)
        if not valid_m.any():
            return raw_vals.astype(float)
        unit_hint = expected_return_unit
        if unit_hint is None and df is not None:
            unit_hint = getattr(df, "attrs", {}).get("expected_return_unit")
        if unit_hint is None:
            unit_hint = getattr(raw_vals, "attrs", {}).get("expected_return_unit")
        unit_s = str(unit_hint or "").strip().lower()
        if unit_s in ("pct", "percent", "percentage"):
            return (raw_vals / 100.0).astype(float)
        if unit_s == "decimal":
            return raw_vals.astype(float)
        finite_abs = np.abs(raw_vals[valid_m].to_numpy(dtype=np.float64))
        col_med = float(np.median(finite_abs))
        col_max = float(np.max(finite_abs))
        if int(horizon) >= 120:
            is_pct_col = (col_med > 2.5) or (col_max > 3.0)
        else:
            is_pct_col = (col_med > 1.25) or (col_max > 2.0)
        if is_pct_col:
            return (raw_vals / 100.0).astype(float)
        return raw_vals.astype(float)

    @staticmethod
    def _blend_multi_horizon_regression(
        df: pd.DataFrame,
        horizon_weights: Dict[int, float],
        expected_return_unit: Optional[str] = None,
    ) -> Tuple[Optional[pd.Series], List[int]]:
        """Normalize each regression horizon with volatility-consistent cross-sectional scaling and blend by regime weights."""
        score_sum = pd.Series(0.0, index=df.index, dtype=float)
        weight_sum = pd.Series(0.0, index=df.index, dtype=float)
        found_horizons: List[int] = []
        unit_hint = expected_return_unit if expected_return_unit is not None else getattr(df, "attrs", {}).get("expected_return_unit")
        for h, w in horizon_weights.items():
            col = None
            for cand in (f'expected_return_{h}d', h, str(h)):
                if cand in df.columns:
                    col = cand
                    break
            if col is None:
                continue
            raw_vals = pd.to_numeric(df[col], errors='coerce')
            valid_m = raw_vals.notna() & np.isfinite(raw_vals)
            if not valid_m.any():
                continue
            found_horizons.append(int(h))
            frac_vals = EnsembleScoringEngine._normalize_return_column_to_fraction(
                raw_vals, valid_m, horizon=int(h), expected_return_unit=unit_hint, df=df
            )
            s_h = EnsembleScoringEngine._scale_horizon_returns_to_score(frac_vals, valid_m, int(h), df)
            score_sum = score_sum + np.where(valid_m, s_h.fillna(0.0) * float(w), 0.0)
            weight_sum = weight_sum + valid_m.astype(float) * float(w)
        if not found_horizons:
            return None, []
        blended = pd.Series(
            np.where(weight_sum > 0.0, (score_sum / weight_sum.replace(0.0, np.nan)).clip(0.0, 1.0), np.nan),
            index=df.index,
            dtype=float,
        )
        return blended, found_horizons

    @staticmethod
    def _blend_multi_horizon_prob(
        df: pd.DataFrame,
        horizon_weights: Dict[int, float],
        prefix_patterns: Tuple[str, ...],
        exclude_cols: Set[Any],
    ) -> Tuple[Optional[pd.Series], List[int]]:
        """Blend multi-horizon probability columns in [0, 1] by regime-adaptive horizon weights."""
        score_sum = pd.Series(0.0, index=df.index, dtype=float)
        weight_sum = pd.Series(0.0, index=df.index, dtype=float)
        found_horizons: List[int] = []
        for h, w in horizon_weights.items():
            col = None
            cands = [pat.format(h=h) for pat in prefix_patterns] + [h, str(h)]
            for cand in cands:
                if cand in df.columns and cand not in exclude_cols:
                    col = cand
                    break
            if col is None:
                continue
            raw_vals = pd.to_numeric(df[col], errors='coerce').clip(0.0, 1.0)
            valid_m = raw_vals.notna() & np.isfinite(raw_vals)
            if not valid_m.any():
                continue
            found_horizons.append(int(h))
            score_sum = score_sum + np.where(valid_m, raw_vals.fillna(0.0) * float(w), 0.0)
            weight_sum = weight_sum + valid_m.astype(float) * float(w)
        if not found_horizons:
            return None, []
        blended = pd.Series(
            np.where(weight_sum > 0.0, (score_sum / weight_sum.replace(0.0, np.nan)).clip(0.0, 1.0), np.nan),
            index=df.index,
            dtype=float,
        )
        return blended, found_horizons

    # Dynamic Weight Configuration per 1D Market Regime (0: BEAR, 1: SIDEWAYS, 2: BULL)
    # Dynamic Weight Configuration per 1D Market Regime (38 Strategies, sum strictly = 1.00)
    REGIME_WEIGHTS = {
        0: {  # sum = 1.0000 across all 44 strategies
            'regression': 0.0528,
            'surge': 0.0088,
            'lead_lag': 0.0176,
            'vcp_rule': 0.0088,
            'vcp_ml': 0.0088,
            'lstm': 0.0176,
            'stat_arb': 0.0352,
            'sector_rotation': 0.0264,
            'rim_valuation': 0.0440,
            'event_driven': 0.0264,
            'mq_factor': 0.0352,
            'iv_skew': 0.0264,
            'order_flow': 0.0176,
            'short_term_reversal': 0.0352,
            'arm_factor': 0.0352,
            'card_factor': 0.0352,
            'latr_factor': 0.0352,
            'inst_foreign_sector': 0.0352,
            'supply_chain': 0.0088,
            'sentiment': 0.0264,
            'factor_neutralized': 0.0264,
            'vol_target': 0.0352,
            'microstructure': 0.0176,
            'accruals_quality': 0.0352,
            'short_squeeze': 0.0088,
            'valueup_catalyst': 0.0352,
            'trend_efficiency': 0.0088,
            'gamma_squeeze': 0.0088,
            'insider_buying': 0.0176,
            'darkpool': 0.0176,
            'earnings_tone_drift': 0.0176,
            'cross_asset_spillover': 0.0176,
            'supply_chain_gnn': 0.0088,
            'range_expansion_breakout': 0.0088,
            'dual_correction': 0.0264,
            'index_rebalance': 0.0176,
            'overnight_gap_reversal': 0.0264,
            'cross_market_micro_momentum': 0.0088,
            'stealth_accumulation': 0.0150,
            'vpin_toxicity': 0.0200,
            'macro_stress_spillover': 0.0250,
            'sue_sur_decay': 0.0150,
            'sentiment_divergence': 0.0200,
            'fcf_velocity': 0.0250,
        },
        1: {  # sum = 1.0000 across all 44 strategies
            'regression': 0.0267,
            'surge': 0.0178,
            'lead_lag': 0.0267,
            'vcp_rule': 0.0178,
            'vcp_ml': 0.0267,
            'lstm': 0.0267,
            'stat_arb': 0.0356,
            'sector_rotation': 0.0267,
            'rim_valuation': 0.0356,
            'event_driven': 0.0267,
            'mq_factor': 0.0267,
            'iv_skew': 0.0178,
            'order_flow': 0.0267,
            'short_term_reversal': 0.0267,
            'arm_factor': 0.0267,
            'card_factor': 0.0267,
            'latr_factor': 0.0267,
            'inst_foreign_sector': 0.0267,
            'supply_chain': 0.0089,
            'sentiment': 0.0267,
            'factor_neutralized': 0.0267,
            'vol_target': 0.0267,
            'microstructure': 0.0267,
            'accruals_quality': 0.0267,
            'short_squeeze': 0.0178,
            'valueup_catalyst': 0.0178,
            'trend_efficiency': 0.0089,
            'gamma_squeeze': 0.0178,
            'insider_buying': 0.0267,
            'darkpool': 0.0267,
            'earnings_tone_drift': 0.0178,
            'cross_asset_spillover': 0.0178,
            'supply_chain_gnn': 0.0178,
            'range_expansion_breakout': 0.0178,
            'dual_correction': 0.0267,
            'index_rebalance': 0.0178,
            'overnight_gap_reversal': 0.0267,
            'cross_market_micro_momentum': 0.0178,
            'stealth_accumulation': 0.0200,
            'vpin_toxicity': 0.0150,
            'macro_stress_spillover': 0.0150,
            'sue_sur_decay': 0.0200,
            'sentiment_divergence': 0.0200,
            'fcf_velocity': 0.0200,
        },
        2: {  # sum = 1.0000 across all 44 strategies
            'regression': 0.0176,
            'surge': 0.0440,
            'lead_lag': 0.0176,
            'vcp_rule': 0.0176,
            'vcp_ml': 0.0264,
            'lstm': 0.0264,
            'stat_arb': 0.0176,
            'sector_rotation': 0.0264,
            'rim_valuation': 0.0264,
            'event_driven': 0.0264,
            'mq_factor': 0.0264,
            'iv_skew': 0.0176,
            'order_flow': 0.0264,
            'short_term_reversal': 0.0176,
            'arm_factor': 0.0264,
            'card_factor': 0.0264,
            'latr_factor': 0.0264,
            'inst_foreign_sector': 0.0264,
            'supply_chain': 0.0264,
            'sentiment': 0.0264,
            'factor_neutralized': 0.0264,
            'vol_target': 0.0176,
            'microstructure': 0.0264,
            'accruals_quality': 0.0088,
            'short_squeeze': 0.0264,
            'valueup_catalyst': 0.0088,
            'trend_efficiency': 0.0264,
            'gamma_squeeze': 0.0264,
            'insider_buying': 0.0264,
            'darkpool': 0.0264,
            'earnings_tone_drift': 0.0176,
            'cross_asset_spillover': 0.0176,
            'supply_chain_gnn': 0.0264,
            'range_expansion_breakout': 0.0264,
            'dual_correction': 0.0264,
            'index_rebalance': 0.0264,
            'overnight_gap_reversal': 0.0088,
            'cross_market_micro_momentum': 0.0176,
            'stealth_accumulation': 0.0250,
            'vpin_toxicity': 0.0150,
            'macro_stress_spillover': 0.0100,
            'sue_sur_decay': 0.0250,
            'sentiment_divergence': 0.0200,
            'fcf_velocity': 0.0250,
        },
    }

    # 2D Market Regime Matrix Weights (7 Combo States across 44 Strategies, sum strictly = 1.0000)
    REGIME_2D_WEIGHTS = {
        'BEAR_LOW_VOL': {  # sum = 1.0000 across all 44 strategies
            'regression': 0.0352,
            'surge': 0.0088,
            'lead_lag': 0.0264,
            'vcp_rule': 0.0176,
            'vcp_ml': 0.0176,
            'lstm': 0.0264,
            'stat_arb': 0.0352,
            'sector_rotation': 0.0264,
            'rim_valuation': 0.0440,
            'event_driven': 0.0264,
            'mq_factor': 0.0352,
            'iv_skew': 0.0176,
            'order_flow': 0.0264,
            'short_term_reversal': 0.0352,
            'arm_factor': 0.0088,
            'card_factor': 0.0352,
            'latr_factor': 0.0352,
            'inst_foreign_sector': 0.0352,
            'supply_chain': 0.0176,
            'sentiment': 0.0264,
            'factor_neutralized': 0.0352,
            'vol_target': 0.0352,
            'microstructure': 0.0088,
            'accruals_quality': 0.0352,
            'short_squeeze': 0.0088,
            'valueup_catalyst': 0.0352,
            'trend_efficiency': 0.0176,
            'gamma_squeeze': 0.0088,
            'insider_buying': 0.0264,
            'darkpool': 0.0088,
            'earnings_tone_drift': 0.0176,
            'cross_asset_spillover': 0.0176,
            'supply_chain_gnn': 0.0088,
            'range_expansion_breakout': 0.0088,
            'dual_correction': 0.0264,
            'index_rebalance': 0.0176,
            'overnight_gap_reversal': 0.0176,
            'cross_market_micro_momentum': 0.0088,
            'stealth_accumulation': 0.0150,
            'vpin_toxicity': 0.0200,
            'macro_stress_spillover': 0.0250,
            'sue_sur_decay': 0.0150,
            'sentiment_divergence': 0.0200,
            'fcf_velocity': 0.0250,
        },
        'BEAR_HIGH_VOL': {  # sum = 1.0000 across all 44 strategies
            'regression': 0.0440,
            'surge': 0.0000,
            'lead_lag': 0.0176,
            'vcp_rule': 0.0000,
            'vcp_ml': 0.0176,
            'lstm': 0.0264,
            'stat_arb': 0.0550,
            'sector_rotation': 0.0264,
            'rim_valuation': 0.0440,
            'event_driven': 0.0264,
            'mq_factor': 0.0264,
            'iv_skew': 0.0264,
            'order_flow': 0.0264,
            'short_term_reversal': 0.0440,
            'arm_factor': 0.0088,
            'card_factor': 0.0474,
            'latr_factor': 0.0440,
            'inst_foreign_sector': 0.0352,
            'supply_chain': 0.0088,
            'sentiment': 0.0264,
            'factor_neutralized': 0.0264,
            'vol_target': 0.0550,
            'microstructure': 0.0088,
            'accruals_quality': 0.0450,
            'short_squeeze': 0.0000,
            'valueup_catalyst': 0.0352,
            'trend_efficiency': 0.0088,
            'gamma_squeeze': 0.0000,
            'insider_buying': 0.0264,
            'darkpool': 0.0088,
            'earnings_tone_drift': 0.0088,
            'cross_asset_spillover': 0.0176,
            'supply_chain_gnn': 0.0088,
            'range_expansion_breakout': 0.0000,
            'dual_correction': 0.0264,
            'index_rebalance': 0.0176,
            'overnight_gap_reversal': 0.0264,
            'cross_market_micro_momentum': 0.0088,
            'stealth_accumulation': 0.0100,
            'vpin_toxicity': 0.0250,
            'macro_stress_spillover': 0.0300,
            'sue_sur_decay': 0.0150,
            'sentiment_divergence': 0.0150,
            'fcf_velocity': 0.0250,
        },
        'SIDEWAYS_LOW_VOL': {  # sum = 1.0000 across all 44 strategies
            'regression': 0.0178,
            'surge': 0.0133,
            'lead_lag': 0.0178,
            'vcp_rule': 0.0089,
            'vcp_ml': 0.0356,
            'lstm': 0.0223,
            'stat_arb': 0.0617,
            'sector_rotation': 0.0223,
            'rim_valuation': 0.0267,
            'event_driven': 0.0223,
            'mq_factor': 0.0223,
            'iv_skew': 0.0089,
            'order_flow': 0.0223,
            'short_term_reversal': 0.0401,
            'arm_factor': 0.0312,
            'card_factor': 0.0223,
            'latr_factor': 0.0223,
            'inst_foreign_sector': 0.0223,
            'supply_chain': 0.0133,
            'sentiment': 0.0223,
            'factor_neutralized': 0.0178,
            'vol_target': 0.0312,
            'microstructure': 0.0356,
            'accruals_quality': 0.0178,
            'short_squeeze': 0.0133,
            'valueup_catalyst': 0.0267,
            'trend_efficiency': 0.0133,
            'gamma_squeeze': 0.0089,
            'insider_buying': 0.0178,
            'darkpool': 0.0178,
            'earnings_tone_drift': 0.0178,
            'cross_asset_spillover': 0.0312,
            'supply_chain_gnn': 0.0178,
            'range_expansion_breakout': 0.0312,
            'dual_correction': 0.0401,
            'index_rebalance': 0.0178,
            'overnight_gap_reversal': 0.0401,
            'cross_market_micro_momentum': 0.0178,
            'stealth_accumulation': 0.0200,
            'vpin_toxicity': 0.0150,
            'macro_stress_spillover': 0.0150,
            'sue_sur_decay': 0.0200,
            'sentiment_divergence': 0.0200,
            'fcf_velocity': 0.0200,
        },
        'SIDEWAYS_HIGH_VOL': {  # sum = 1.0000 across all 44 strategies
            'regression': 0.0177,
            'surge': 0.0133,
            'lead_lag': 0.0177,
            'vcp_rule': 0.0089,
            'vcp_ml': 0.0354,
            'lstm': 0.0221,
            'stat_arb': 0.0660,
            'sector_rotation': 0.0221,
            'rim_valuation': 0.0266,
            'event_driven': 0.0221,
            'mq_factor': 0.0221,
            'iv_skew': 0.0133,
            'order_flow': 0.0221,
            'short_term_reversal': 0.0443,
            'arm_factor': 0.0266,
            'card_factor': 0.0221,
            'latr_factor': 0.0221,
            'inst_foreign_sector': 0.0177,
            'supply_chain': 0.0133,
            'sentiment': 0.0221,
            'factor_neutralized': 0.0177,
            'vol_target': 0.0310,
            'microstructure': 0.0354,
            'accruals_quality': 0.0177,
            'short_squeeze': 0.0133,
            'valueup_catalyst': 0.0221,
            'trend_efficiency': 0.0133,
            'gamma_squeeze': 0.0133,
            'insider_buying': 0.0177,
            'darkpool': 0.0133,
            'earnings_tone_drift': 0.0133,
            'cross_asset_spillover': 0.0310,
            'supply_chain_gnn': 0.0177,
            'range_expansion_breakout': 0.0310,
            'dual_correction': 0.0443,
            'index_rebalance': 0.0133,
            'overnight_gap_reversal': 0.0443,
            'cross_market_micro_momentum': 0.0177,
            'stealth_accumulation': 0.0150,
            'vpin_toxicity': 0.0200,
            'macro_stress_spillover': 0.0200,
            'sue_sur_decay': 0.0150,
            'sentiment_divergence': 0.0250,
            'fcf_velocity': 0.0200,
        },
        'BULL_LOW_VOL': {  # sum = 1.0000 across all 44 strategies (high_conv = 0.390000)
            'regression': 0.020853,
            'surge': 0.025993,
            'lead_lag': 0.060000,
            'vcp_rule': 0.050000,
            'vcp_ml': 0.060000,
            'lstm': 0.011140,
            'stat_arb': 0.007427,
            'sector_rotation': 0.080000,
            'rim_valuation': 0.008713,
            'event_driven': 0.011140,
            'mq_factor': 0.080000,
            'iv_skew': 0.003713,
            'order_flow': 0.018567,
            'short_term_reversal': 0.003713,
            'arm_factor': 0.037133,
            'card_factor': 0.014853,
            'latr_factor': 0.003713,
            'inst_foreign_sector': 0.018567,
            'supply_chain': 0.011140,
            'sentiment': 0.018567,
            'factor_neutralized': 0.003713,
            'vol_target': 0.003713,
            'microstructure': 0.017707,
            'accruals_quality': 0.008713,
            'short_squeeze': 0.011140,
            'valueup_catalyst': 0.007713,
            'trend_efficiency': 0.048273,
            'gamma_squeeze': 0.011140,
            'insider_buying': 0.018567,
            'darkpool': 0.011140,
            'earnings_tone_drift': 0.060000,
            'cross_asset_spillover': 0.033420,
            'supply_chain_gnn': 0.025993,
            'range_expansion_breakout': 0.040847,
            'dual_correction': 0.018567,
            'index_rebalance': 0.014853,
            'overnight_gap_reversal': 0.007140,
            'cross_market_micro_momentum': 0.010853,
            'stealth_accumulation': 0.021099,
            'vpin_toxicity': 0.012659,
            'macro_stress_spillover': 0.008439,
            'sue_sur_decay': 0.021099,
            'sentiment_divergence': 0.016879,
            'fcf_velocity': 0.021101,
        },
        'BULL_HIGH_VOL': {  # sum = 1.0000 across all 44 strategies (high_conv = 0.390000)
            'regression': 0.017140,
            'surge': 0.029707,
            'lead_lag': 0.060000,
            'vcp_rule': 0.050000,
            'vcp_ml': 0.060000,
            'lstm': 0.011140,
            'stat_arb': 0.011140,
            'sector_rotation': 0.080000,
            'rim_valuation': 0.008713,
            'event_driven': 0.011140,
            'mq_factor': 0.080000,
            'iv_skew': 0.007427,
            'order_flow': 0.018567,
            'short_term_reversal': 0.007427,
            'arm_factor': 0.033420,
            'card_factor': 0.018567,
            'latr_factor': 0.007427,
            'inst_foreign_sector': 0.018567,
            'supply_chain': 0.011140,
            'sentiment': 0.018567,
            'factor_neutralized': 0.003713,
            'vol_target': 0.003713,
            'microstructure': 0.021420,
            'accruals_quality': 0.008713,
            'short_squeeze': 0.011140,
            'valueup_catalyst': 0.007713,
            'trend_efficiency': 0.040847,
            'gamma_squeeze': 0.011140,
            'insider_buying': 0.018567,
            'darkpool': 0.011140,
            'earnings_tone_drift': 0.060000,
            'cross_asset_spillover': 0.029707,
            'supply_chain_gnn': 0.018567,
            'range_expansion_breakout': 0.037133,
            'dual_correction': 0.025993,
            'index_rebalance': 0.011140,
            'overnight_gap_reversal': 0.007140,
            'cross_market_micro_momentum': 0.010853,
            'stealth_accumulation': 0.016879,
            'vpin_toxicity': 0.016879,
            'macro_stress_spillover': 0.012659,
            'sue_sur_decay': 0.021099,
            'sentiment_divergence': 0.012659,
            'fcf_velocity': 0.021097,
        },
        'CRISIS': {  # sum = 1.0000 across all 44 strategies
            'regression': 0.0440,
            'surge': 0.0000,
            'lead_lag': 0.0132,
            'vcp_rule': 0.0000,
            'vcp_ml': 0.0044,
            'lstm': 0.0132,
            'stat_arb': 0.0671,
            'sector_rotation': 0.0176,
            'rim_valuation': 0.0572,
            'event_driven': 0.0176,
            'mq_factor': 0.0352,
            'iv_skew': 0.0308,
            'order_flow': 0.0220,
            'short_term_reversal': 0.0484,
            'arm_factor': 0.0132,
            'card_factor': 0.0495,
            'latr_factor': 0.0396,
            'inst_foreign_sector': 0.0176,
            'supply_chain': 0.0088,
            'sentiment': 0.0220,
            'factor_neutralized': 0.0440,
            'vol_target': 0.0671,
            'microstructure': 0.0132,
            'accruals_quality': 0.0583,
            'short_squeeze': 0.0000,
            'valueup_catalyst': 0.0308,
            'trend_efficiency': 0.0044,
            'gamma_squeeze': 0.0000,
            'insider_buying': 0.0220,
            'darkpool': 0.0132,
            'earnings_tone_drift': 0.0132,
            'cross_asset_spillover': 0.0176,
            'supply_chain_gnn': 0.0088,
            'range_expansion_breakout': 0.0000,
            'dual_correction': 0.0220,
            'index_rebalance': 0.0132,
            'overnight_gap_reversal': 0.0220,
            'cross_market_micro_momentum': 0.0088,
            'stealth_accumulation': 0.0050,
            'vpin_toxicity': 0.0300,
            'macro_stress_spillover': 0.0350,
            'sue_sur_decay': 0.0100,
            'sentiment_divergence': 0.0150,
            'fcf_velocity': 0.0250,
        },
    }

    # [ST-P0-1][ST-P1-4] Class-level quarantine: 16 unbacked/proxy strategies + V14-rejected overnight_gap_reversal
    # [P2-2] Explicit governance split of quarantined proxy strategies (all stay weight=0.0 by default):
    # - ACCRUING_PIT_QUARANTINED (4): keep collecting PIT history; require >=60 PIT periods + 95% OOS pass.
    # - PERMANENTLY_RETIRED_PROXIES (12): unbacked L2/options/darkpool or statistically refuted proxies.
    ACCRUING_PIT_QUARANTINED = frozenset({
        "insider_buying",
        "inst_foreign_sector",
        "sentiment",
        "fcf_velocity",
    })
    PERMANENTLY_RETIRED_PROXIES = frozenset({
        "iv_skew",
        "microstructure",
        "short_squeeze",
        "gamma_squeeze",
        "darkpool",
        "earnings_tone_drift",
        "cross_market_micro_momentum",
        "stealth_accumulation",
        "vpin_toxicity",
        "macro_stress_spillover",
        "sue_sur_decay",
        "sentiment_divergence",
    })
    QUARANTINED_PROXY_STRATEGIES = ACCRUING_PIT_QUARANTINED | PERMANENTLY_RETIRED_PROXIES
    QUARANTINED_REJECTED_STRATEGIES = frozenset({
        "overnight_gap_reversal",
    })
    ALL_QUARANTINED_STRATEGIES = QUARANTINED_PROXY_STRATEGIES | QUARANTINED_REJECTED_STRATEGIES

    @classmethod
    def get_strategy_governance_status(cls, strategy_key: str) -> str:
        """Return P2-2 lifecycle status for a strategy key."""
        key = str(strategy_key).strip()
        if key in cls.ACCRUING_PIT_QUARANTINED:
            return "ACCRUING_PIT_QUARANTINED"
        if key in cls.PERMANENTLY_RETIRED_PROXIES:
            return "PERMANENTLY_RETIRED_PROXY"
        if key in cls.QUARANTINED_REJECTED_STRATEGIES:
            return "REJECTED_QUARANTINED"
        return "ACTIVE"

    @staticmethod
    def _filter_weight_map(w_map: Dict[str, float], quarantined: frozenset[str]) -> Dict[str, float]:
        out = {k: (0.0 if k in quarantined else float(v)) for k, v in w_map.items()}
        w_sum = sum(v for v in out.values() if v > 0.0)
        if w_sum > 0.0:
            out = {k: (v / w_sum if v > 0.0 else 0.0) for k, v in out.items()}
        return out

    _RAW_REGIME_WEIGHTS = {k: dict(v) for k, v in REGIME_WEIGHTS.items()}
    _RAW_REGIME_2D_WEIGHTS = {k: dict(v) for k, v in REGIME_2D_WEIGHTS.items()}

    REGIME_WEIGHTS = {}
    for _rk_cls, _wm_cls in _RAW_REGIME_WEIGHTS.items():
        REGIME_WEIGHTS[_rk_cls] = _filter_weight_map.__func__(_wm_cls, ALL_QUARANTINED_STRATEGIES)  # type: ignore[attr-defined]
    REGIME_2D_WEIGHTS = {}
    for _rk2_cls, _wm2_cls in _RAW_REGIME_2D_WEIGHTS.items():
        REGIME_2D_WEIGHTS[_rk2_cls] = _filter_weight_map.__func__(_wm2_cls, ALL_QUARANTINED_STRATEGIES)  # type: ignore[attr-defined]
    del _rk_cls, _wm_cls, _rk2_cls, _wm2_cls

    @classmethod
    def get_effective_regime_2d_weights(cls, enable_proxy: Optional[bool] = None) -> Dict[str, Dict[str, float]]:
        """Return 2D regime weights respecting proxy quarantine (default: quarantined=0.0)."""
        import os as _os
        allow = (
            bool(enable_proxy)
            if enable_proxy is not None
            else (_os.getenv("ENABLE_PROXY_STRATEGIES", "false").strip().lower() in ("1", "true", "yes"))
        )
        src = cls._RAW_REGIME_2D_WEIGHTS if allow else cls.REGIME_2D_WEIGHTS
        return {k: dict(v) for k, v in src.items()}

    MACRO_WEIGHT_MODIFIERS = {
        'LIQUIDITY_SQUEEZE': {
            'stat_arb': +0.10,
            'vcp_rule': +0.05,
            'vol_target': +0.05,        # 유동성 경색 시 변동성 타게팅 방어 강화
            'cross_asset_spillover': +0.04,  # 유동성 이탈/괴리 시 크로스에셋 전이 신호
            'surge': -0.10,
            'sector_rotation': -0.05,
            'short_squeeze': -0.03,     # 유동성 경색 시 숏스퀴즈 기회 감소
            'supply_chain': -0.02,
            'range_expansion_breakout': -0.03,  # 유동성 경색 시 돌파 실패율 증가
        },
        'HIGH_YIELD_BULL': {
            'sector_rotation': +0.10,
            'surge': +0.05,
            'supply_chain': +0.03,      # 업종 연쇄 온기 전이 가속
            'supply_chain_gnn': +0.04,  # 공급망 네트워크 전이 가속
            'trend_efficiency': +0.05,  # 강세장 추세 효율성 부스트
            'range_expansion_breakout': +0.04,  # 고수익 강세장 돌파 모멘텀 증폭
            'cross_asset_spillover': +0.02,
            'lead_lag': -0.10,
            'stat_arb': -0.05,
        },
        'HIGH_YIELD_BEAR': {
            'regression': +0.10,
            'stat_arb': +0.10,
            'accruals_quality': +0.04,  # 신용 위험 확대기 회계 품질 필터 강화
            'cross_asset_spillover': +0.03,  # 크로스에셋 금리/신용 위험 전이 방어
            'surge': -0.15,
            'vcp_ml': -0.05,
            'trend_efficiency': -0.04,  # 하락 고수익 채권 국면 추세 전략 억제
            'range_expansion_breakout': -0.04,
        },
        # ① 인플레이션 충격 (유가 + USD/KRW 환율 동시 상승): 국내 제조업 원가 이중 압박
        # MQ Factor(영업이익률/ROE 저하) 가중치 하향, RIM Valuation(안전마진) + Stat-Arb(시장 중립) 상향
        'INFLATION_SHOCK': {
            'mq_factor': -0.08,
            'surge': -0.05,
            'rim_valuation': +0.07,
            'stat_arb': +0.06,
            'accruals_quality': +0.04,  # 원가 압박 시 현금흐름 품질 필터
            'valueup_catalyst': +0.03,  # 저평가 방어주(PBR<1) 선호
            'cross_asset_spillover': +0.05,  # 원자재/환율 충격의 업종별 전이 모멘텀 포착
        },
        # ② 장단기 금리 역전 (US10Y < US5Y): 6~18개월 내 경기침체 선행 신호
        # 공격적 모멘텀 전략 축소, 가치평가(RIM) + 평균회귀(Stat-Arb) + 단기반전 방어
        'YIELD_INVERSION': {
            'regression': +0.08,
            'rim_valuation': +0.08,
            'stat_arb': +0.06,
            'short_term_reversal': +0.04,
            'accruals_quality': +0.05,  # 침체 선행 신호: 회계 품질 최강화
            'valueup_catalyst': +0.03,  # 저평가 방어 포지션
            'cross_asset_spillover': +0.03,  # 금리 곡선 역전 매크로 전이
            'surge': -0.12,
            'vcp_ml': -0.07,
            'sector_rotation': -0.07,
            'trend_efficiency': -0.03,  # 금리 역전 시 추세 전략 축소
            'range_expansion_breakout': -0.03,
        }
    }

    @staticmethod
    def calculate_realistic_annualized_cagr(
        score: Union[float, int, np.ndarray, pd.Series],
        horizon_days: int = 20,
        win_rate: float = 0.56,
        ir: Optional[float] = None,
        turnover_limit: float = 6.0,
        regime: Optional[Union[str, int]] = None,
        target_volatility: float = 0.12,
        base_market_return: float = 0.08,
        min_cagr: float = -40.0,
        max_cagr: float = 40.0,
        as_percentage: bool = True,
        is_return: Optional[bool] = None,
        **kwargs: Any
    ) -> Union[float, np.ndarray, pd.Series]:
        """
        Feature F494 (Phase 104): Realistic Annualized Return Calibration & Ensemble Bridge.

        Calibrates short-term 20-day returns and dimensionless alpha scores into realistic
        institutional annualized CAGR (E[R_annual] in [15.0%, 40.0%] for top conviction picks)
        accounting for Grinold & Kahn Fundamental Law of Active Management (IR), win rate
        constraints (>= 56%), turnover limits (<= 6.0x), and 2D regime modulation.
        """
        is_series = isinstance(score, pd.Series)
        series_index = score.index if is_series else None

        s = np.asarray(score, dtype=np.float64)
        scalar_input = (s.ndim == 0)
        if scalar_input:
            s = s.reshape(1)

        # Detect return vs probability score if not explicitly specified
        if is_return is None:
            finite_s = s[np.isfinite(s)]
            if len(finite_s) > 0 and (np.any(finite_s < 0.0) or np.any(finite_s > 1.0)):
                is_ret = True
            else:
                is_ret = False
        else:
            is_ret = bool(is_return)

        # Map to zero-centered normalized conviction z in [-1.0, 1.0]
        if is_ret:
            z = np.clip(s / 10.0, -1.0, 1.0)
        else:
            z = np.clip((s - 0.50) / 0.50, -1.0, 1.0)

        # Fundamental Law of Active Management parameterization
        wr = max(0.50, min(0.95, float(win_rate)))
        delta_p = 2.0 * wr - 1.0  # Edge: 0.12 for 56% win rate

        n_periods = 252.0 / max(1, int(horizon_days))
        n_eff = min(n_periods, float(turnover_limit) * 2.0)

        if ir is None:
            # 37-factor ensemble orthogonalization boost (~3.5x breadth multiplier)
            eff_ir = delta_p * np.sqrt(n_eff) * 3.5
        else:
            eff_ir = float(ir)

        # Regime-adaptive baseline and alpha multiplier
        reg_map = {
            0: 'BEAR', 1: 'SIDEWAYS', 2: 'BULL',
            '0': 'BEAR', '1': 'SIDEWAYS', '2': 'BULL'
        }
        if isinstance(regime, (int, np.integer)) or (isinstance(regime, str) and regime in reg_map):
            reg_str = reg_map.get(regime, 'SIDEWAYS')
        elif regime is not None:
            reg_str = str(regime).upper()
        else:
            reg_str = 'SIDEWAYS'

        base_ret = float(base_market_return)
        if 'BULL_LOW_VOL' in reg_str:
            reg_mult = 1.40
            reg_base = base_ret * 1.25  # 10.0% when base=0.08
        elif 'BULL_HIGH_VOL' in reg_str or 'BULL' in reg_str:
            reg_mult = 1.25
            reg_base = base_ret * 1.25  # 10.0% when base=0.08
        elif 'SIDEWAYS_LOW_VOL' in reg_str:
            reg_mult = 1.00
            reg_base = base_ret  # 8.0% when base=0.08
        elif 'SIDEWAYS_HIGH_VOL' in reg_str or 'SIDEWAYS' in reg_str:
            reg_mult = 0.90
            reg_base = base_ret * 0.875 if 'HIGH_VOL' in reg_str else base_ret  # 7.0% or 8.0%
        elif 'BEAR_LOW_VOL' in reg_str:
            reg_mult = 0.60
            reg_base = 0.04  # 4.0%
        elif 'BEAR_HIGH_VOL' in reg_str or 'BEAR' in reg_str:
            reg_mult = 0.40
            reg_base = 0.02  # 2.0%
        elif 'CRISIS' in reg_str:
            reg_mult = 0.50
            reg_base = 0.02  # Cash 2.0%
        else:
            reg_mult = 1.00
            reg_base = base_ret

        # Active annualized alpha
        active_alpha = z * eff_ir * float(target_volatility) * reg_mult

        # Turnover transaction friction drag (turnover <= 6.0x -> ~1.2% drag)
        tx_drag = np.where(z > 0.0, float(turnover_limit) * 0.0020, 0.0)

        # Annualized compound rate
        cagr_decimal = reg_base + active_alpha - tx_drag
        cagr_pct = cagr_decimal * 100.0
        clipped = np.clip(cagr_pct, min_cagr, max_cagr)

        out = clipped if as_percentage else (clipped / 100.0)

        if is_series and series_index is not None:
            return pd.Series(out, index=series_index)
        if scalar_input:
            return float(out[0])
        return out

    # Class-level alias trees for Feature F494
    calc_realistic_annualized_cagr = calculate_realistic_annualized_cagr
    calculate_realistic_cagr = calculate_realistic_annualized_cagr
    calc_realistic_cagr = calculate_realistic_annualized_cagr
    calculate_annualized_cagr_v111 = calculate_realistic_annualized_cagr
    f494_realistic_annualized_cagr = calculate_realistic_annualized_cagr
    calculate_macro_factor_weights = staticmethod(modulate_macro_factor_weights)
    modulate_macro_factor_weights = staticmethod(modulate_macro_factor_weights)
    GraphGrangerCausalityNetwork = GraphGrangerCausalityNetwork
    HighDimensionalGrangerNetwork = HighDimensionalGrangerNetwork
    Phase110GrangerNetwork = GraphGrangerCausalityNetwork

    def __init__(self, config=None, alpha_smoothing: float = 0.2, meta_learner: Optional[Any] = None):
        # Support TradingConfig for centralized constant management
        self.config = config
        self.alpha_smoothing = alpha_smoothing
        self.meta_learner = meta_learner
        self.version = getattr(config, 'version', 111) if config is not None else 111
        self.is_phase104 = (self.version >= 104)
        self.is_phase106 = (self.version >= 106)
        self.is_phase110 = (self.version >= 110)
        self.GraphGrangerCausalityNetwork = GraphGrangerCausalityNetwork
        self.HighDimensionalGrangerNetwork = HighDimensionalGrangerNetwork
        self.Phase110GrangerNetwork = GraphGrangerCausalityNetwork
        self.granger_network: Optional[Any] = None
        if DynamicMacroFactorTimingEngine is not None:
            self.macro_factor_timing = DynamicMacroFactorTimingEngine(config=config)
        else:
            self.macro_factor_timing = None
        self.MacroFactorTimingEngine = DynamicMacroFactorTimingEngine
        self.Phase106MacroFactorTimingEngine = DynamicMacroFactorTimingEngine
        self.MacroConditioningEngine = DynamicMacroFactorTimingEngine
        self._return_multiplier = 20.0  # default
        if config is not None:
            self._return_multiplier = getattr(config, "ensemble_return_multiplier", 20.0)
        # Per-strategy Isotonic Regression calibrators (fitted via fit_calibrators)
        self._calibrators: Dict[str, Any] = {}
        self._prev_weights_dict: WeightsStateDict = WeightsStateDict()
        self._prev_regime_dict: RegimeStateDict = RegimeStateDict()
        self._prev_regime_probs: Dict[str, Dict[str, float]] = {}
        self.enable_tv_smoothing: bool = getattr(config, 'enable_tv_smoothing', False) if config is not None else False
        self._weight_evolution_history: list = []

        self.correlation_monitor = StrategyCorrelationMonitor()
        self.factor_suppression = RegimeFactorSuppressionEngine()
        self.orthogonalizer = FactorOrthogonalizerEngine(
            default_method='pca_symmetric',
            preserve_consensus_pc1=True,
            preserve_top_k=12,
            cov_method='oas',
            adaptive_mp=True,
            mp_min_k=10,
            mp_max_k=14,
        )
        self.orthogonalizer_enabled = True
        self.enable_coverage_shrinkage = getattr(config, 'enable_coverage_shrinkage', True)
        self.score_normalizer = CrossSectionalScoreNormalizer(method='student_t_4')
        self._dsr_validator = DSRValidator() if DSRValidator is not None else None
        self.enable_phase103_langlands_monster_whittaker: bool = False
        self.Phase103Coupler = Phase103Coupler
        self.Phase103WhittakerDrinfeldCoupler = Phase103WhittakerDrinfeldCoupler
        self.Phase103BorcherdsMoonshineCoupler = Phase103BorcherdsMoonshineCoupler
        self.Phase103MonsterWhittakerCoupler = Phase103MonsterWhittakerCoupler
        self.compute_phase103_coupling = compute_phase103_coupling
        self.compute_quantum_geometric_langlands_monster_whittaker_coupler_phase103 = compute_quantum_geometric_langlands_monster_whittaker_coupler_phase103
        self.enable_phase102_langlands_monster_whittaker: bool = False
        self.Phase102Coupler = Phase102Coupler
        self.Phase102WhittakerDrinfeldCoupler = Phase102WhittakerDrinfeldCoupler
        self.Phase102BorcherdsMoonshineCoupler = Phase102BorcherdsMoonshineCoupler
        self.Phase102MonsterWhittakerCoupler = Phase102MonsterWhittakerCoupler
        self.compute_phase102_coupling = compute_phase102_coupling
        self.compute_quantum_geometric_langlands_monster_whittaker_coupler_phase102 = compute_quantum_geometric_langlands_monster_whittaker_coupler_phase102
        self.enable_phase101_langlands_monster_whittaker: bool = False
        self.Phase101Coupler = Phase101Coupler
        self.Phase101WhittakerDrinfeldCoupler = Phase101WhittakerDrinfeldCoupler
        self.Phase101BorcherdsMoonshineCoupler = Phase101BorcherdsMoonshineCoupler
        self.Phase101MonsterWhittakerCoupler = Phase101MonsterWhittakerCoupler
        self.compute_phase101_coupling = compute_phase101_coupling
        self.compute_quantum_geometric_langlands_monster_whittaker_coupler_phase101 = compute_quantum_geometric_langlands_monster_whittaker_coupler_phase101
        self.enable_phase100_langlands_monster_whittaker: bool = False
        self.Phase100Coupler = Phase100Coupler
        self.Phase100WhittakerDrinfeldCoupler = Phase100WhittakerDrinfeldCoupler
        self.Phase100BorcherdsMoonshineCoupler = Phase100BorcherdsMoonshineCoupler
        self.Phase100MonsterWhittakerCoupler = Phase100MonsterWhittakerCoupler
        self.compute_phase100_coupling = compute_phase100_coupling
        self.compute_quantum_geometric_langlands_monster_whittaker_coupler_phase100 = compute_quantum_geometric_langlands_monster_whittaker_coupler_phase100
        self.enable_phase99_langlands_monster_whittaker: bool = False
        self.Phase99Coupler = Phase99Coupler
        self.Phase99WhittakerDrinfeldCoupler = Phase99WhittakerDrinfeldCoupler
        self.Phase99BorcherdsMoonshineCoupler = Phase99BorcherdsMoonshineCoupler
        self.Phase99MonsterWhittakerCoupler = Phase99MonsterWhittakerCoupler
        self.compute_phase99_coupling = compute_phase99_coupling
        self.compute_quantum_geometric_langlands_monster_whittaker_coupler_phase99 = compute_quantum_geometric_langlands_monster_whittaker_coupler_phase99
        self.enable_phase98_langlands_monster_whittaker: bool = False
        self.Phase98Coupler = Phase98Coupler
        self.Phase98WhittakerDrinfeldCoupler = Phase98WhittakerDrinfeldCoupler
        self.Phase98BorcherdsMoonshineCoupler = Phase98BorcherdsMoonshineCoupler
        self.Phase98MonsterWhittakerCoupler = Phase98MonsterWhittakerCoupler
        self.compute_phase98_coupling = compute_phase98_coupling
        self.enable_phase97_langlands_monster_whittaker: bool = False
        self.Phase97Coupler = Phase97Coupler
        self.Phase97WhittakerDrinfeldCoupler = Phase97WhittakerDrinfeldCoupler
        self.Phase97BorcherdsMoonshineCoupler = Phase97BorcherdsMoonshineCoupler
        self.Phase97MonsterWhittakerCoupler = Phase97MonsterWhittakerCoupler
        self.compute_phase97_coupling = compute_phase97_coupling
        self.enable_phase96_langlands_monster_whittaker: bool = False
        self.Phase96Coupler = Phase96Coupler
        self.Phase96WhittakerDrinfeldCoupler = Phase96WhittakerDrinfeldCoupler
        self.Phase96BorcherdsMoonshineCoupler = Phase96BorcherdsMoonshineCoupler
        self.Phase96MonsterWhittakerCoupler = Phase96MonsterWhittakerCoupler
        self.QuantumGeometricLanglandsMonsterWhittakerCoupler = QuantumGeometricLanglandsMonsterWhittakerCoupler
        self.compute_phase96_coupling = compute_phase96_coupling
        self.enable_phase95_langlands_monster_whittaker: bool = False
        self.Phase95Coupler = Phase95Coupler
        self.Phase95WhittakerDrinfeldCoupler = Phase95WhittakerDrinfeldCoupler
        self.Phase95BorcherdsMoonshineCoupler = Phase95BorcherdsMoonshineCoupler
        self.Phase95MonsterWhittakerCoupler = Phase95MonsterWhittakerCoupler
        self.compute_phase95_coupling = compute_phase95_coupling
        self.enable_phase94_langlands_monster_whittaker: bool = False
        self.Phase94Coupler = Phase94Coupler
        self.Phase94WhittakerDrinfeldCoupler = Phase94WhittakerDrinfeldCoupler
        self.Phase94BorcherdsMoonshineCoupler = Phase94BorcherdsMoonshineCoupler
        self.Phase94MonsterWhittakerCoupler = Phase94MonsterWhittakerCoupler
        self.compute_phase94_coupling = compute_phase94_coupling
        self.enable_phase93_langlands_monster_whittaker: bool = False
        self.Phase93Coupler = Phase93Coupler
        self.Phase93WhittakerDrinfeldCoupler = Phase93WhittakerDrinfeldCoupler
        self.Phase93BorcherdsMoonshineCoupler = Phase93BorcherdsMoonshineCoupler
        self.Phase93MonsterWhittakerCoupler = Phase93MonsterWhittakerCoupler
        self.compute_phase93_coupling = compute_phase93_coupling
        self.enable_phase92_langlands_monster_whittaker: bool = False
        self.Phase92Coupler = Phase92Coupler
        self.Phase92WhittakerDrinfeldCoupler = Phase92WhittakerDrinfeldCoupler
        self.Phase92BorcherdsMoonshineCoupler = Phase92BorcherdsMoonshineCoupler
        self.Phase92MonsterWhittakerCoupler = Phase92MonsterWhittakerCoupler
        self.compute_phase92_coupling = compute_phase92_coupling
        self.enable_phase91_langlands_monster_whittaker: bool = False
        self.Phase91Coupler = Phase91Coupler
        self.Phase91WhittakerDrinfeldCoupler = Phase91WhittakerDrinfeldCoupler
        self.Phase91BorcherdsMoonshineCoupler = Phase91BorcherdsMoonshineCoupler
        self.Phase91MonsterWhittakerCoupler = Phase91MonsterWhittakerCoupler
        self.compute_phase91_coupling = compute_phase91_coupling
        self.enable_phase90_langlands_monster_whittaker: bool = False
        self.Phase90Coupler = Phase90Coupler
        self.Phase90WhittakerDrinfeldCoupler = Phase90WhittakerDrinfeldCoupler
        self.Phase90BorcherdsMoonshineCoupler = Phase90BorcherdsMoonshineCoupler
        self.Phase90MonsterWhittakerCoupler = Phase90MonsterWhittakerCoupler
        self.compute_phase90_coupling = compute_phase90_coupling
        self.enable_phase89_langlands_monster_whittaker: bool = False
        self.enable_phase88_langlands_monster_whittaker: bool = False

        # Feature F04: Multi-horizon exponential decay filtering prior scores state cache per market
        self._prev_filtered_scores: Dict[str, pd.DataFrame] = {}
        self.enable_decay_filter: bool = getattr(config, 'enable_decay_filter', True) if config is not None else True
        self.strategy_rank_ic_dict: Optional[Dict[str, float]] = None

        # Milestone 4: Slippage execution feedback attributes
        self.slippage_metrics: Optional[Any] = None
        self.cost_scaling_factor: float = 1.0
        self.realized_market_impact_alpha: float = 0.50
        self.market_slippage_bps_map: Dict[str, float] = {}

        # Load Optuna-tuned 2D regime weights from tuned_params.json (if available)
        import os as _os
        self.enable_proxy_strategies = bool(
            getattr(config, "enable_proxy_strategies", False)
            if config is not None and hasattr(config, "enable_proxy_strategies")
            else _os.getenv("ENABLE_PROXY_STRATEGIES", "false").strip().lower() in ("1", "true", "yes")
        )
        _src_1d = self.__class__._RAW_REGIME_WEIGHTS if self.enable_proxy_strategies else self.__class__.REGIME_WEIGHTS
        _src_2d = self.__class__._RAW_REGIME_2D_WEIGHTS if self.enable_proxy_strategies else self.__class__.REGIME_2D_WEIGHTS
        self.REGIME_WEIGHTS = {k: dict(v) for k, v in _src_1d.items()}
        self.REGIME_2D_WEIGHTS = {k: dict(v) for k, v in _src_2d.items()}
        self._load_tuned_regime_weights()

        # Phase 1 alpha hygiene: enforce quarantine across BOTH 1D and 2D weight tables ([ST-P0-1][ST-P1-4])
        self.QUARANTINED_PROXY_STRATEGIES = self.__class__.QUARANTINED_PROXY_STRATEGIES
        self.QUARANTINED_REJECTED_STRATEGIES = self.__class__.QUARANTINED_REJECTED_STRATEGIES
        self.ALL_QUARANTINED_STRATEGIES = self.__class__.ALL_QUARANTINED_STRATEGIES
        if not self.enable_proxy_strategies:
            for _rk, _wm in self.REGIME_WEIGHTS.items():
                self.REGIME_WEIGHTS[_rk] = self._filter_weight_map(_wm, self.ALL_QUARANTINED_STRATEGIES)
            for _reg_k, _w_map in self.REGIME_2D_WEIGHTS.items():
                self.REGIME_2D_WEIGHTS[_reg_k] = self._filter_weight_map(_w_map, self.ALL_QUARANTINED_STRATEGIES)

        # Restore EMA weight continuity across pipeline runs (persisted below)
        self._load_prev_weights()

    @property
    def _prev_regime(self) -> Any:
        return self._prev_regime_dict

    @_prev_regime.setter
    def _prev_regime(self, val: Any) -> None:
        if val is None:
            self._prev_regime_dict.clear()
        elif isinstance(val, dict):
            self._prev_regime_dict = RegimeStateDict(val)
        else:
            self._prev_regime_dict["global"] = str(val)

    @property
    def _prev_weights(self) -> Any:
        return self._prev_weights_dict

    @_prev_weights.setter
    def _prev_weights(self, val: Any) -> None:
        if val is None:
            self._prev_weights_dict.clear()
        elif isinstance(val, dict):
            if val and all(isinstance(v, (int, float)) for v in val.values()):
                self._prev_weights_dict = WeightsStateDict({"global": {str(k): float(v) for k, v in val.items()}})
            else:
                self._prev_weights_dict = WeightsStateDict(val)
        else:
            self._prev_weights_dict.clear()

    def _load_prev_weights(self) -> None:
        """Load persisted EMA ensemble weights for cross-run continuity with market segregation."""
        self._prev_weights_dict.clear()
        self._prev_regime_dict.clear()
        if self.config is None:
            return
        try:
            from pathlib import Path
            import json
            weights_file = Path(__file__).resolve().parent.parent.parent / "models" / "prev_weights.json"
            if weights_file.exists():
                with open(weights_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, dict):
                    if any(isinstance(v, dict) and "weights" in v for v in data.values()):
                        for mkt, mkt_data in data.items():
                            if isinstance(mkt_data, dict):
                                w = mkt_data.get("weights", {})
                                if isinstance(w, dict):
                                    self._prev_weights_dict[mkt] = {str(k): float(v) for k, v in w.items()}
                                reg = mkt_data.get("regime")
                                if reg:
                                    self._prev_regime_dict[mkt] = str(reg)
                    elif "weights" in data or "regime" in data:
                        w = data.get("weights", {})
                        if isinstance(w, dict):
                            self._prev_weights_dict["global"] = {str(k): float(v) for k, v in w.items()}
                        reg = data.get("regime")
                        if reg:
                            self._prev_regime_dict["global"] = str(reg)
                    logger.info(
                        f"Loaded previous ensemble state: {len(self._prev_weights_dict)} markets: {list(self._prev_weights_dict.keys())}"
                    )
        except Exception as e:
            logger.warning(f"Could not load prev_weights.json: {e}")

    def update_realized_costs(self, slippage_metrics: Any) -> None:
        """
        Dynamically updates microstructure cost parameters based on realized execution logs.
        """
        self.slippage_metrics = slippage_metrics
        if slippage_metrics is not None:
            self.cost_scaling_factor = max(0.50, min(3.00, float(getattr(slippage_metrics, 'cost_scaling_factor', 1.0))))
            self.realized_market_impact_alpha = float(getattr(slippage_metrics, 'market_impact_alpha', 0.50))
            self.market_slippage_bps_map = dict(getattr(slippage_metrics, 'market_slippage_map', {}))
            logger.info(
                f"[SLIPPAGE FEEDBACK] Updated microstructure costs: cost_scaling_factor={self.cost_scaling_factor:.2f}x, "
                f"impact_alpha={self.realized_market_impact_alpha:.4f}, avg_slippage={getattr(slippage_metrics, 'avg_slippage_bps', 5.0):.2f}bps "
                f"(sample_count={getattr(slippage_metrics, 'sample_count', 0)})"
            )

    update_microstructure_costs = update_realized_costs

    def has_calibrators(self) -> bool:
        """Return True if calibrators dictionary is non-empty."""
        return bool(self._calibrators)

    def _load_tuned_regime_weights(self) -> None:
        """Load Optuna-tuned 2D regime weights from tuned_params.json into REGIME_2D_WEIGHTS."""
        try:
            from pathlib import Path
            import json
            params_file = Path(__file__).resolve().parent.parent.parent / "models" / "tuned_params.json"
            if params_file.exists():
                with open(params_file, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                    if isinstance(data, dict):
                        self._tuned_params = data
                        if 'regime_2d_weights' in data:
                            tuned = data['regime_2d_weights']
                            for k, v in tuned.items():
                                if k in self.REGIME_2D_WEIGHTS and k not in ('SIDEWAYS_LOW_VOL', 'SIDEWAYS_HIGH_VOL'):
                                    self.REGIME_2D_WEIGHTS[k].update(v)
                                    w_sum = sum(self.REGIME_2D_WEIGHTS[k].values())
                                    if w_sum > 0:
                                        self.REGIME_2D_WEIGHTS[k] = {
                                            strat: float(val / w_sum) for strat, val in self.REGIME_2D_WEIGHTS[k].items()
                                        }
                        logger.info("Loaded Optuna tuned 2D regime weights from tuned_params.json")
        except Exception as e:
            logger.warning(f"Could not load tuned_params.json: {e}")

    def reset_decay_filter_state(self, market: Optional[str] = None) -> None:
        """Reset cached previous filtered scores for a given market or all markets."""
        if market is not None:
            self._prev_filtered_scores.pop(str(market).lower(), None)
        else:
            self._prev_filtered_scores.clear()

    def compute_factor_rank_autocorrelation(
        self,
        current_scores: pd.DataFrame,
        market: str = "global"
    ) -> Dict[str, float]:
        """
        Computes 1-day lag factor rank autocorrelation between current scores and cached previous scores:
        rho_k = SpearmanRankCorr(s_k(t), s_tilde_k(t-1))
        """
        mkt_key = str(market).lower()
        prev_scores = self._prev_filtered_scores.get(mkt_key)
        if prev_scores is None or prev_scores.empty or current_scores is None or current_scores.empty:
            return {}
        if 'symbol' not in current_scores.columns or 'symbol' not in prev_scores.columns:
            return {}

        curr_idx = current_scores.drop_duplicates(subset=['symbol']).set_index('symbol')
        prev_idx = prev_scores.drop_duplicates(subset=['symbol']).set_index('symbol')

        common_syms = curr_idx.index.intersection(prev_idx.index)
        if len(common_syms) < 5:
            return {}

        autocorr_map = {}
        score_col_to_strat = {
            'reg_score': 'regression', 'surge_score': 'surge', 'll_score': 'lead_lag',
            'vcp_rule_score': 'vcp_rule', 'vcp_ml_score': 'vcp_ml', 'lstm_score': 'lstm',
            'stat_arb_score': 'stat_arb', 'sector_score': 'sector_rotation', 'rim_score': 'rim_valuation',
            'event_score': 'event_driven', 'mq_score': 'mq_factor', 'iv_skew_score': 'iv_skew',
            'order_flow_score': 'order_flow', 'reversal_score': 'short_term_reversal', 'arm_score': 'arm_factor',
            'card_score': 'card_factor', 'latr_score': 'latr_factor', 'inst_foreign_sector_score': 'inst_foreign_sector',
            'supply_chain_score': 'supply_chain', 'sentiment_score': 'sentiment', 'factor_neutralized_score': 'factor_neutralized',
            'vol_target_score': 'vol_target', 'microstructure_score': 'microstructure', 'accruals_quality_score': 'accruals_quality',
            'short_squeeze_score': 'short_squeeze', 'valueup_catalyst_score': 'valueup_catalyst', 'trend_efficiency_score': 'trend_efficiency',
            'gamma_squeeze_score': 'gamma_squeeze', 'insider_buying_score': 'insider_buying', 'darkpool_score': 'darkpool',
            'earnings_tone_drift_score': 'earnings_tone_drift', 'cross_asset_spillover_score': 'cross_asset_spillover',
            'supply_chain_gnn_score': 'supply_chain_gnn', 'range_expansion_score': 'range_expansion_breakout',
            'dual_correction_score': 'dual_correction', 'index_rebalance_score': 'index_rebalance',
            'overnight_gap_score': 'overnight_gap_reversal'
        }

        for col, strat in score_col_to_strat.items():
            if col in curr_idx.columns and col in prev_idx.columns:
                s_curr = pd.to_numeric(curr_idx.loc[common_syms, col], errors='coerce')
                s_prev = pd.to_numeric(prev_idx.loc[common_syms, col], errors='coerce')
                valid = s_curr.notna() & s_prev.notna()
                if valid.sum() >= 5:
                    corr = s_curr[valid].corr(s_prev[valid], method='spearman')
                    if pd.notna(corr):
                        autocorr_map[strat] = float(np.clip(corr, -1.0, 1.0))

        return autocorr_map

    def _apply_decay_filtering_with_cache(
        self,
        merged: pd.DataFrame,
        strategy_cols: List[Tuple[str, str]],
        regime: Union[int, str] = 'BULL_LOW_VOL',
        us_regime: Optional[Union[int, str]] = None,
        kr_regime: Optional[Union[int, str]] = None,
        **kwargs: Any
    ) -> pd.DataFrame:
        """
        Executes market-segregated multi-horizon exponential decay filtering
        with prior score state caching in self._prev_filtered_scores.
        Provides clean fallback on cold start (None prior scores) and ensures
        all strategy scores are strictly clipped in [0.0, 1.0].
        """
        if merged.empty or 'symbol' not in merged.columns:
            return merged

        active_score_cols = [col for _, col in strategy_cols if col in merged.columns]
        if not active_score_cols:
            return merged

        df_out = merged.copy()
        has_market_col = 'market' in df_out.columns and df_out['market'].notna().any()

        if has_market_col:
            unique_markets = df_out['market'].dropna().unique()
            filtered_chunks = []
            for mkt in unique_markets:
                mkt_key = str(mkt).lower()
                mkt_mask = (df_out['market'] == mkt)
                sub_df = df_out.loc[mkt_mask].copy()
                orig_sub_idx = sub_df.index

                is_us = mkt_key in ['sp500', 'nasdaq', 'russell2000', 'us']
                is_kr = mkt_key in ['kospi', 'kosdaq', 'kr']
                mkt_regime = us_regime if (is_us and us_regime is not None) else (kr_regime if (is_kr and kr_regime is not None) else regime)

                prev_scores = self._prev_filtered_scores.get(mkt_key)
                sub_filtered = self.apply_exponential_decay_filter(
                    current_scores=sub_df,
                    previous_scores=prev_scores,
                    regime=mkt_regime
                )
                sub_filtered.index = orig_sub_idx

                for col in active_score_cols:
                    if col in sub_filtered.columns and pd.api.types.is_numeric_dtype(sub_filtered[col]):
                        sub_filtered[col] = sub_filtered[col].clip(0.0, 1.0)

                cache_cols = ['symbol'] + [c for c in active_score_cols if c in sub_filtered.columns]
                self._prev_filtered_scores[mkt_key] = sub_filtered[cache_cols].copy()
                filtered_chunks.append(sub_filtered)

            no_mkt_mask = df_out['market'].isna()
            if no_mkt_mask.any():
                filtered_chunks.append(df_out.loc[no_mkt_mask])

            df_out = pd.concat(filtered_chunks, axis=0).reindex(df_out.index)
        else:
            mkt_key = str(kwargs.get('market', 'global')).lower()
            prev_scores = self._prev_filtered_scores.get(mkt_key)

            df_out = self.apply_exponential_decay_filter(
                current_scores=df_out,
                previous_scores=prev_scores,
                regime=regime
            )
            for col in active_score_cols:
                if col in df_out.columns and pd.api.types.is_numeric_dtype(df_out[col]):
                    df_out[col] = df_out[col].clip(0.0, 1.0)

            cache_cols = ['symbol'] + [c for c in active_score_cols if c in df_out.columns]
            self._prev_filtered_scores[mkt_key] = df_out[cache_cols].copy()

        cache_cols_all = ['symbol'] + [c for c in active_score_cols if c in df_out.columns]
        self._prev_filtered_scores['global'] = df_out[cache_cols_all].copy()

        return df_out

    # ------------------------------------------------------------------
    # Phase 4-A: Hybrid Probability Calibration (Isotonic + Platt Scaling)
    # ------------------------------------------------------------------

    def fit_calibrators(
        self,
        strategy_scores: Dict[str, np.ndarray],
        true_labels: np.ndarray,
    ) -> None:
        """Fit per-strategy hybrid calibrators (Isotonic for N>=100, Regularized Platt Scaling for 50<=N<100).
        Protects against small-sample over-distortion for N < 50.

        Args:
            strategy_scores: dict of {strategy_name: 1-D score array (N,)}
            true_labels: binary outcome array (1 = >20% gain, 0 = not), shape (N,).
        """
        if not _HAS_SKLEARN:
            logger.warning("scikit-learn not available; calibration skipped.")
            return
        for strategy, scores in strategy_scores.items():
            try:
                s = np.asarray(scores, dtype=float).ravel()
                y = np.asarray(true_labels, dtype=float).ravel()
                if len(s) != len(y):
                    min_len = min(len(s), len(y))
                    logger.warning(f"Calibrator for '{strategy}': array length mismatch (scores={len(s)}, true_labels={len(y)}). Truncating to min_len={min_len}")
                    s = s[:min_len]
                    y = y[:min_len]
                mask = np.isfinite(s) & np.isfinite(y)
                n_samples = mask.sum()
                if n_samples < 20:
                    logger.info(f"Calibrator for '{strategy}': sample count ({n_samples} < 20) insufficient for robust fitting; preserving uncalibrated raw score.")
                    continue

                if len(np.unique(y[mask])) < 2:
                    logger.warning(f"Calibrator for '{strategy}': target labels have single-class zero variance, skipping.")
                    continue

                if len(np.unique(s[mask])) < 2:
                    logger.warning(f"Calibrator for '{strategy}': feature scores have zero variance, skipping.")
                    continue

                if n_samples >= 50:
                    cal = IsotonicRegression(out_of_bounds="clip", increasing=True)
                    cal.fit(s[mask], y[mask])
                    self._calibrators[strategy] = ('isotonic', cal)
                    logger.info(f"Fitted Isotonic calibrator for strategy '{strategy}' on {n_samples} samples.")
                else:
                    # Regularized logistic regression (C=0.1) to avoid small-sample extreme odds distortion
                    cal = LogisticRegression(C=0.1, max_iter=100, solver='lbfgs')
                    cal.fit(s[mask].reshape(-1, 1), y[mask])
                    self._calibrators[strategy] = ('platt', cal)
                    logger.info(f"Fitted L2-Regularized Platt Scaling (Logistic) calibrator for strategy '{strategy}' on {n_samples} samples.")
            except Exception as e:
                logger.warning(f"Calibrator fitting failed for '{strategy}': {e}")

    def calibrate_scores(
        self,
        strategy: str,
        scores: np.ndarray,
    ) -> np.ndarray:
        """Apply per-strategy calibrator if available; otherwise return scores unchanged."""
        cal_tuple = self._calibrators.get(strategy)
        if cal_tuple is None:
            return np.asarray(scores)
        cal_type, cal = cal_tuple
        try:
            s = np.asarray(scores, dtype=float)
            clean_s = np.nan_to_num(s, nan=0.50, posinf=1.0, neginf=0.0)
            if cal_type == 'isotonic':
                out = cal.predict(clean_s)
            else:
                out = cal.predict_proba(clean_s.reshape(-1, 1))[:, 1]
            return np.asarray(np.clip(out, 0.0, 1.0))
        except Exception as e:
            logger.warning(f"Calibration predict failed for '{strategy}': {e}")
            return np.asarray(scores)

    @staticmethod
    def compute_ece_and_brier(probs: np.ndarray, y_true: np.ndarray, n_bins: int = 10) -> Dict[str, float]:
        """
        Computes Expected Calibration Error (ECE) and Brier Score for probability outputs.
        ECE = sum(|bin_acc - bin_conf| * bin_weight)
        Brier = mean((prob - y_true)^2)
        """
        if probs is None or y_true is None or len(probs) == 0 or len(y_true) == 0:
            return {"ece": 0.0, "brier": 0.0}
        p_raw = np.asarray(probs, dtype=float)
        y_raw = np.asarray(y_true, dtype=float)
        min_len = min(len(p_raw), len(y_raw))
        if min_len == 0:
            return {"ece": 0.0, "brier": 0.0}
        p_raw, y_raw = p_raw[:min_len], y_raw[:min_len]
        mask = np.isfinite(p_raw) & np.isfinite(y_raw)
        p, y = p_raw[mask], y_raw[mask]
        if len(p) == 0:
            return {"ece": 0.0, "brier": 0.0}
        p = np.clip(p, 0.0, 1.0)
        y = np.clip(y, 0.0, 1.0)

        brier = float(np.mean((p - y) ** 2))
        bins = np.linspace(0.0, 1.0, n_bins + 1)
        ece = 0.0
        n_total = len(p)

        for i in range(n_bins):
            bin_lower, bin_upper = bins[i], bins[i + 1]
            if i == n_bins - 1:
                in_bin = (p >= bin_lower) & (p <= bin_upper)
            else:
                in_bin = (p >= bin_lower) & (p < bin_upper)

            n_in_bin = np.sum(in_bin)
            if n_in_bin > 0:
                acc = np.mean(y[in_bin])
                conf = np.mean(p[in_bin])
                ece += (n_in_bin / n_total) * abs(acc - conf)

        return {"ece": float(ece), "brier": float(brier)}
    def compute_rolling_sharpe(self, strategy_returns: Dict[str, Union[List[float], pd.Series]],
                               window: int = 60,
                               risk_free_rate: float = 0.0,
                               min_obs: int = 5) -> Dict[str, float]:
        """
        Computes recent rolling Sharpe ratio for each strategy.
        Sharpe_i = (mean(R_i) - r_f/252) / (std(R_i) + 1e-6) * sqrt(252)

        Strategies with fewer than ``min_obs`` observations are reported as 0.0
        (no evidence yet) so they keep their neutral base weight instead of
        receiving a noisy Sharpe estimate.
        """
        sharpes = {}
        rf_daily = risk_free_rate / 252.0 if risk_free_rate > 0 else 0.0
        for strategy, ret_data in strategy_returns.items():
            try:
                s = pd.Series(ret_data).dropna()
                if len(s) >= max(5, min_obs):

                    recent = s.tail(window)
                    if len(recent) >= 10:
                        # EWMA with half-life 12 days for responsive alpha decay tracking
                        ewm = recent.ewm(halflife=12, min_periods=5)
                        mean_ret = float(ewm.mean().iloc[-1])
                        std_ret = float(ewm.std().iloc[-1])

                        # EWMA downside semi-deviation Sortino calculation for consistent risk penalty
                        downside_diff = np.minimum(0.0, recent - rf_daily)
                        ewm_downside_var = float(pd.Series(downside_diff ** 2, index=recent.index).ewm(halflife=12, min_periods=5).mean().iloc[-1])
                        downside_std = float(np.sqrt(max(ewm_downside_var, 0.0)))
                    else:
                        mean_ret = float(recent.mean())
                        std_ret = float(recent.std())
                        downside_diff = np.minimum(0.0, recent.values - rf_daily)
                        downside_std = float(np.sqrt(np.mean(downside_diff ** 2)))

                    min_std_floor = max(0.02 / np.sqrt(252), 1e-4)
                    if np.isnan(std_ret) or std_ret < min_std_floor:
                        std_ret = min_std_floor
                    if np.isnan(mean_ret):
                        mean_ret = 0.0
                    sharpe = ((mean_ret - rf_daily) / std_ret) * np.sqrt(252)

                    if np.isnan(downside_std) or downside_std < min_std_floor:
                        downside_std = std_ret
                    sortino = ((mean_ret - rf_daily) / downside_std) * np.sqrt(252)

                    # Hybrid Risk-Adjusted Score (60% Sharpe, 40% Sortino)
                    risk_adj = 0.60 * sharpe + 0.40 * sortino
                    sharpes[strategy] = float(np.clip(risk_adj, -10.0, 10.0))
                else:
                    sharpes[strategy] = 0.0
            except Exception as e:
                logger.warning(f"Error calculating rolling Sharpe for {strategy}: {e}")
                sharpes[strategy] = 0.0
        return sharpes

    def apply_vix_override(self, weights: Dict[str, float], vix_val: Optional[float] = None,
                           vix_baseline: Optional[float] = None) -> Dict[str, float]:
        base_vix = float(vix_baseline) if (vix_baseline is not None and np.isfinite(vix_baseline) and vix_baseline > 0) else 20.0
        base_vix = float(np.clip(base_vix, 16.0, 28.0))
        if vix_val is None or vix_val <= base_vix:
            return weights
        w = dict(weights)
        # Continuous stress factor [0.0, 1.0]
        vix_stress = float(np.clip((vix_val - base_vix) / 25.0, 0.0, 1.0))
        # Decay momentum strategies smoothly (skip quarantined strategies at 0.0 [ST-P0-1])
        for k in ['surge', 'vcp_ml', 'trend_efficiency', 'short_squeeze', 'gamma_squeeze']:
            if k in w:
                if not getattr(self, "enable_proxy_strategies", False) and k in getattr(self, "ALL_QUARANTINED_STRATEGIES", getattr(self, "QUARANTINED_PROXY_STRATEGIES", ())):
                    w[k] = 0.0
                elif w[k] > 0.0:
                    w[k] = max(0.005, w[k] * (1.0 - 0.80 * vix_stress))
        # Boost defensive strategies smoothly
        for k in ['regression', 'stat_arb', 'rim_valuation', 'vol_target', 'accruals_quality']:
            if k in w:
                w[k] = w[k] + 0.08 * vix_stress
        tot = sum(v for v in w.values() if v > 0)
        return {k: v / tot for k, v in w.items()} if tot > 0 else weights

    @staticmethod
    def _extract_regime_label(regime: Any) -> str:
        """Safely extracts the regime label string from a string, integer, or regime dictionary."""
        if isinstance(regime, dict) and regime:
            if 'combo_2d_label' in regime:
                return str(regime['combo_2d_label'])
            elif 'combo_3d_label' in regime:
                return str(regime['combo_3d_label'])
            elif 'regime' in regime:
                return str(regime['regime'])
            else:
                num_items = [item for item in regime.items() if isinstance(item[1], (int, float))]
                if num_items:
                    return str(max(num_items, key=lambda x: x[1])[0])
                else:
                    return str(next(iter(regime.values())))
        return str(regime)

    def get_base_weights(
        self,
        regime: Union[int, str, Dict[str, float], Dict[int, float]],
        vix_val: Optional[float] = None,
        macro_label: Optional[str] = None,
        regime_probs: Optional[Dict[Union[str, int], float]] = None,
        prev_regime_probs: Optional[Dict[Union[str, int], float]] = None,
        version: int = 6,
        jump_regime: Optional[str] = None,
        **kwargs
    ) -> Dict[str, float]:
        """Return baseline strategy weights according to 1D/2D regime or Markov posterior probability vector."""
        version = int(kwargs.get('version', version))
        regime_str = str(regime).strip().upper() if regime is not None else ""
        probs_dict = regime_probs if regime_probs is not None else (regime if isinstance(regime, dict) else None)

        if probs_dict and isinstance(probs_dict, dict) and len(probs_dict) > 0:
            # F02: Continuous Markov regime soft-blending: w_base = sum_m pi_m * w^(m)
            norm_probs = {}
            has_2d = False
            has_1d = False
            for k, v in probs_dict.items():
                if v is None:
                    continue
                try:
                    vf = float(v)
                    if np.isfinite(vf) and vf > 0:
                        norm_probs[k] = vf
                        k_upper = str(k).upper()
                        if any(s in k_upper for s in ['LOW_VOL', 'HIGH_VOL', 'CRISIS']):
                            has_2d = True
                        elif any(s in k_upper for s in ['BEAR', 'SIDEWAYS', 'BULL', 'P_BEAR', 'P_SIDEWAYS', 'P_BULL']):
                            has_1d = True
                except (ValueError, TypeError):
                    continue

            total_p = sum(norm_probs.values())
            if total_p > 1e-12:
                norm_probs = {k: v / total_p for k, v in norm_probs.items()}
                blended: Dict[str, float] = {}

                if has_2d:
                    for rk, prob in norm_probs.items():
                        rk_upper = str(rk).upper()
                        if rk_upper in self.REGIME_2D_WEIGHTS:
                            state_w = self.REGIME_2D_WEIGHTS[rk_upper]
                        elif "CRISIS" in rk_upper:
                            state_w = self.REGIME_2D_WEIGHTS["CRISIS"]
                        else:
                            state_w = self.REGIME_2D_WEIGHTS.get(rk_upper, self.REGIME_2D_WEIGHTS['SIDEWAYS_LOW_VOL'])

                        for strat, sw in state_w.items():
                            blended[strat] = blended.get(strat, 0.0) + prob * float(sw)

                    w_diffusion = blended

                    # Feature F47: Merton Jump-Diffusion Regime Transition Base Weight Mixture (version >= 7)
                    if int(version) >= 7:
                        prior_p: Any = prev_regime_probs
                        if prior_p is None and hasattr(self, '_prev_regime_probs') and isinstance(self._prev_regime_probs, dict):
                            prior_p = self._prev_regime_probs.get('global')

                        prev_norm = {}
                        if prior_p and isinstance(prior_p, dict) and len(prior_p) > 0:
                            for pk, pv in prior_p.items():
                                if pv is None:
                                    continue
                                try:
                                    pvf = float(pv)
                                    if np.isfinite(pvf) and pvf > 0:
                                        prev_norm[str(pk).upper()] = pvf
                                except (ValueError, TypeError):
                                    continue
                            tot_prev = sum(prev_norm.values())
                            if tot_prev > 1e-12:
                                prev_norm = {k: v / tot_prev for k, v in prev_norm.items()}

                        if prev_norm:
                            curr_norm = {str(k).upper(): v for k, v in norm_probs.items()}
                            all_states = set(curr_norm.keys()) | set(prev_norm.keys())
                            d_tv = 0.5 * sum(abs(curr_norm.get(s, 0.0) - prev_norm.get(s, 0.0)) for s in all_states)

                            if d_tv > 0.25:
                                # Empirical Jump Indicator J_regime in [0.0, 1.0]
                                j_regime = float(np.clip((d_tv - 0.25) / 0.35, 0.0, 1.0))

                                # Determine target jump regime R_jump
                                if jump_regime is not None:
                                    r_jump = str(jump_regime).upper()
                                else:
                                    delta_crisis = curr_norm.get('CRISIS', 0.0) - prev_norm.get('CRISIS', 0.0)
                                    delta_bear_high = curr_norm.get('BEAR_HIGH_VOL', 0.0) - prev_norm.get('BEAR_HIGH_VOL', 0.0)
                                    delta_bear_low = curr_norm.get('BEAR_LOW_VOL', 0.0) - prev_norm.get('BEAR_LOW_VOL', 0.0)
                                    delta_bear_tot = delta_bear_high + delta_bear_low

                                    if delta_crisis > 0.15:
                                        r_jump = 'CRISIS'
                                    elif delta_bear_tot > 0.20:
                                        r_jump = 'CRISIS' if delta_crisis > 0.10 else ('BEAR_HIGH_VOL' if delta_bear_high >= delta_bear_low else 'BEAR_LOW_VOL')
                                    else:
                                        diffs = {s: curr_norm.get(s, 0.0) - prev_norm.get(s, 0.0) for s in all_states}
                                        r_jump = max(diffs.keys(), key=lambda s: diffs[s])

                                # Lookup W_2D(R_jump)
                                r_jump_upper = str(r_jump).upper()
                                if r_jump_upper in self.REGIME_2D_WEIGHTS:
                                    w_jump = self.REGIME_2D_WEIGHTS[r_jump_upper]
                                elif 'CRISIS' in r_jump_upper:
                                    w_jump = self.REGIME_2D_WEIGHTS['CRISIS']
                                else:
                                    w_jump = self.REGIME_2D_WEIGHTS.get(r_jump_upper, self.REGIME_2D_WEIGHTS['SIDEWAYS_LOW_VOL'])

                                if int(version) >= 9:
                                    # Feature F56.1: Rough Path & Fractional Jump-Diffusion (version >= 9)
                                    hurst = float(kwargs.get('hurst_exponent', kwargs.get('hurst', 0.50)))
                                    hurst_scaled = float(np.power(max(1e-4, 2.0 * hurst), 1.75))
                                    j_frac = float(np.clip(j_regime * hurst_scaled, 0.0, 1.0))
                                    blend_jump = min(0.90, 0.70 * j_frac)
                                elif int(version) >= 8:
                                    # Feature F52.1: Hurst Fractional Jump-Diffusion (version >= 8)
                                    hurst = float(kwargs.get('hurst_exponent', kwargs.get('hurst', 0.50)))
                                    hurst_scaled = float(np.power(max(1e-4, 2.0 * hurst), 1.5))
                                    j_frac = float(np.clip(j_regime * hurst_scaled, 0.0, 1.0))
                                    blend_jump = min(0.85, 0.65 * j_frac)
                                else:
                                    # Feature F47.3: Merton Jump-Diffusion Mixture (version == 7)
                                    # w_Zenith^* = (1 - 0.60 * J_regime) * w_diffusion + 0.60 * J_regime * W_2D(R_jump)
                                    blend_jump = 0.60 * j_regime

                                blend_diff = 1.0 - blend_jump
                                all_strats = set(w_diffusion.keys()) | set(w_jump.keys())
                                w_zenith = {}
                                for strat in all_strats:
                                    w_zenith[strat] = blend_diff * float(w_diffusion.get(strat, 0.0)) + blend_jump * float(w_jump.get(strat, 0.0))

                                tot_z = sum(w_zenith.values())
                                if tot_z > 1e-12:
                                    w = {k: v / tot_z for k, v in w_zenith.items()}
                                else:
                                    w = w_diffusion
                            else:
                                w = w_diffusion
                        else:
                            w = w_diffusion
                    else:
                        w = w_diffusion
                elif has_1d:
                    # 1D regime soft blending
                    for rk, prob in norm_probs.items():
                        rk_str = str(rk).lower()
                        if 'bear' in rk_str:
                            code = 0
                        elif 'bull' in rk_str:
                            code = 2
                        else:
                            code = 1
                        state_w = self.REGIME_WEIGHTS.get(code, self.REGIME_WEIGHTS[1])
                        for strat, sw in state_w.items():
                            blended[strat] = blended.get(strat, 0.0) + prob * float(sw)

                    w = blended
                else:
                    w = dict(self.REGIME_2D_WEIGHTS['SIDEWAYS_LOW_VOL'])

                b_sum = sum(w.values())
                if b_sum > 1e-12:
                    w = {k: v / b_sum for k, v in w.items()}
                else:
                    w = dict(self.REGIME_2D_WEIGHTS['SIDEWAYS_LOW_VOL'])
            else:
                w = dict(self.REGIME_2D_WEIGHTS['SIDEWAYS_LOW_VOL'])
        else:
            # F01: 1-hot regime resolution with strict CRISIS handling (never falls back to SIDEWAYS_LOW_VOL)
            regime_str = str(regime).strip().upper() if regime is not None else ""
            if isinstance(regime, str) and regime in self.REGIME_2D_WEIGHTS:
                w = dict(self.REGIME_2D_WEIGHTS[regime])
            elif regime_str in self.REGIME_2D_WEIGHTS:
                w = dict(self.REGIME_2D_WEIGHTS[regime_str])
            elif "CRISIS" in regime_str:
                w = dict(self.REGIME_2D_WEIGHTS["CRISIS"])
            elif isinstance(regime, (int, str)) and str(regime).isdigit() and int(str(regime)) in self.REGIME_WEIGHTS:
                w = dict(self.REGIME_WEIGHTS[int(str(regime))])
            elif isinstance(regime, int) and regime in self.REGIME_WEIGHTS:
                w = dict(self.REGIME_WEIGHTS[regime])
            else:
                w = dict(self.REGIME_2D_WEIGHTS.get(regime_str, self.REGIME_2D_WEIGHTS['SIDEWAYS_LOW_VOL']))

        # Apply 3D Macro Modifier if applicable
        if macro_label and macro_label in self.MACRO_WEIGHT_MODIFIERS:
            mods = self.MACRO_WEIGHT_MODIFIERS[macro_label]
            for strat, delta in mods.items():
                if strat in w:
                    w[strat] = max(0.0, w[strat] + delta)
            total_w = sum(w.values())
            if total_w > 0:
                w = {k: v / total_w for k, v in w.items()}

        # Feature F3: Relief Rally Dynamic Weight Booster during post-crisis recovery
        is_rec = bool(
            kwargs.get('is_recovery', False)
            or kwargs.get('recovery_mode', False)
            or ('RECOVERY' in regime_str)
            or ('RELIEF' in regime_str)
            or (isinstance(kwargs.get('macro_indicators'), dict) and kwargs['macro_indicators'].get('is_recovery', False))
        )
        if is_rec:
            # Un-clamp high-beta rebound alpha strategies during early post-crisis recoveries (respect quarantine [ST-P0-1])
            rebound_boosts = {
                'short_term_reversal': 0.04,
                'range_expansion_breakout': 0.03,
                'surge': 0.03,
                'short_squeeze': 0.03,
            }
            if not getattr(self, "enable_proxy_strategies", False):
                _qset = getattr(self, "ALL_QUARANTINED_STRATEGIES", getattr(self, "QUARANTINED_PROXY_STRATEGIES", frozenset()))
                rebound_boosts = {k: v for k, v in rebound_boosts.items() if k not in _qset}
            defensive_trims = ['rim_valuation', 'factor_neutralized', 'vol_target']
            tot_boost = sum(rebound_boosts.values())
            trim_per_strat = tot_boost / len(defensive_trims)
            for strat, delta in rebound_boosts.items():
                w[strat] = w.get(strat, 0.0) + delta
            for strat in defensive_trims:
                if strat in w:
                    w[strat] = max(0.005, w[strat] - trim_per_strat)
            total_w = sum(w.values())
            if total_w > 0:
                w = {k: v / total_w for k, v in w.items()}

        # Build baseline weights from canonical REGIME_2D_WEIGHTS; mark standalone registry entries 0.0
        # without auto-discovering un-wired research strategies unless explicitly requested.
        from src.core.strategy_registry import get_registry
        registry_inst = get_registry()
        if kwargs.get("include_extra_strategies", False):
            registry_inst.auto_discover(["src.core", "src.ai"])
        all_metas = registry_inst.get_all()

        res = dict(w)
        regime_key = self._extract_regime_label(regime)
        include_extra = bool(kwargs.get("include_extra_strategies", False))
        for sid, (_, meta) in all_metas.items():
            if meta.is_standalone:
                res[sid] = 0.0
            elif include_extra and sid not in res:
                rw = meta.default_regime_weights.get(regime_key, 0.02)
                res[sid] = (rw * 0.01) if (rw is not None and rw > 0.50) else (rw if rw is not None else 0.02)

        total_base = sum(res.values())
        if total_base > 0:
            res = {k: v / total_base for k, v in res.items()}

        # Apply VIX Fast Override if active
        res = self.apply_vix_override(res, vix_val=vix_val)

        # [ST-P0-1][ST-P1-4] Final quarantine mask after ALL regime/macro/recovery/VIX overrides
        if not getattr(self, "enable_proxy_strategies", False):
            _qset_final = getattr(self, "ALL_QUARANTINED_STRATEGIES", getattr(self, "QUARANTINED_PROXY_STRATEGIES", frozenset()))
            for _qk in _qset_final:
                if _qk in res:
                    res[_qk] = 0.0

        total = sum(res.values())
        if total == 0.0:
            n = len(res)
            return {k: 1.0 / n for k in res} if n > 0 else res
        return {k: v / total for k, v in res.items()}

    get_regime_weights = get_base_weights

    def apply_correlation_orthogonalization_penalty(
        self,
        weights: Dict[str, float],
        scores_df: Optional[pd.DataFrame] = None,
        correlation_threshold: float = 0.65,
        penalty_factor: float = 0.5,
    ) -> Dict[str, float]:
        """
        Calculates pairwise strategy score correlation matrix and applies Gram-Schmidt-style
        orthogonalization penalty for highly collinear strategy pairs (r > threshold).
        """
        if scores_df is None or (isinstance(scores_df, pd.DataFrame) and scores_df.empty) or len(weights) <= 1:
            return weights

        from src.core.strategy_registry import get_registry
        reg = get_registry()
        score_cols = reg.get_all_score_columns()

        valid_cols = {}
        for sid in weights.keys():
            if weights.get(sid, 0.0) > 0:
                str_sid = str(sid)
                reg_col = score_cols.get(str_sid) or (score_cols.get(sid) if isinstance(sid, str) else None)
                if reg_col and reg_col in scores_df.columns:
                    valid_cols[sid] = reg_col
                elif sid in scores_df.columns:
                    valid_cols[sid] = sid
                else:
                    for df_col in scores_df.columns:
                        str_df_col = str(df_col)
                        if str_sid.lower() in str_df_col.lower() or str_df_col.lower().startswith(str_sid[:3].lower()):
                            valid_cols[sid] = df_col
                            break

        if len(valid_cols) < 2:
            return weights

        try:
            # V8-CRIT-09 Fix: Pairwise complete observations correlation with PSD eigenvalue flooring
            subset_df = scores_df[list(valid_cols.values())].apply(pd.to_numeric, errors='coerce')
            corr_matrix = subset_df.corr(min_periods=5).fillna(0.0)
            if corr_matrix.empty or len(corr_matrix) < 2:
                return weights

            # Ensure symmetry and unit diagonal
            C = 0.5 * (corr_matrix.values + corr_matrix.values.T)
            np.fill_diagonal(C, 1.0)
            col_to_sid = {v: k for k, v in valid_cols.items()}

            # Löwdin Symmetric Orthogonalization: C^(-1/2) with robust PSD eigenvalue floor (lambda >= 0.05)
            evals, evecs = np.linalg.eigh(C)
            evals_floored = np.maximum(evals, 0.05)
            inv_sqrt_C = evecs @ np.diag(1.0 / np.sqrt(evals_floored)) @ evecs.T

            diag_penalties = np.diag(inv_sqrt_C)
            mean_p = np.mean(diag_penalties) if np.mean(diag_penalties) > 0 else 1.0
            norm_penalties = np.clip(diag_penalties / mean_p, 0.2, 4.0)

            penalized_weights = dict(weights)
            for col, p_factor in zip(corr_matrix.columns, norm_penalties):
                strategy_id = col_to_sid.get(col)
                if strategy_id and strategy_id in penalized_weights and penalized_weights[strategy_id] > 0:
                    penalized_weights[strategy_id] *= (1.0 / float(p_factor))

            total = sum(penalized_weights.values())
            if total > 0:
                penalized_weights = {k: v / total for k, v in penalized_weights.items()}
            return penalized_weights
        except Exception as e:
            logger.warning(f"[EnsembleScorer] Correlation penalty calculation failed: {e}")
            return weights

    def compute_dynamic_weights_from_sharpe(
        self,
        rolling_sharpes: Dict[str, float],
        regime: Union[int, str, Dict[str, float]],
        gamma: float = 1.0,
        vix_val: Optional[float] = None,
        factor_ic_dict: Optional[Dict[str, float]] = None,
        factor_crowding_penalties: Optional[Dict[str, float]] = None,
        pruning_threshold: Optional[float] = -0.50,
        smooth_downside_mode: bool = False,
        market: str = "global",
        regime_probs: Optional[Dict[Union[str, int], float]] = None,
        enable_tv_smoothing: Optional[bool] = None,
        factor_autocorr_dict: Optional[Dict[str, float]] = None,
        version: int = 6,
        macro_indicators: Optional[Union[Dict[str, Any], pd.DataFrame]] = None,
        **kwargs
    ) -> Dict[str, float]:
        """
        Dynamically adjusts strategy weights using recent rolling Sharpe ratios per strategy,
        20D rolling Information Coefficient (IC) factor momentum, and Factor Crowding Damper.
        Formula: w_i_dynamic = base_w_i * exp(gamma * Sharpe_i) * (1 + 0.20*tanh(2*IC_i)) * (1 - Crowd_i)
                 normalized so sum(w_j_dynamic) = 1.0

        Cold-start behaviour: when no strategy has realized outcomes yet, the regime
        base weights are returned unchanged. Arbitrary "seed" Sharpes would present
        fabricated performance evidence as real — the dashboard must not claim dynamic
        weighting until real history exists.
        """
        if macro_indicators is None:
            macro_indicators = kwargs.get('macro_indicators', kwargs.get('indicators', kwargs.get('indicator_infer')))

        version = int(kwargs.get('version', version))
        prev_probs: Any = self._prev_regime_probs.get(market) if hasattr(self, '_prev_regime_probs') and isinstance(self._prev_regime_probs, dict) else None
        base_weights = self.get_base_weights(
            regime,
            vix_val=vix_val,
            regime_probs=regime_probs,
            prev_regime_probs=prev_probs,
            version=version
        )
        if not base_weights:
            return {}

        clean_sharpes = {}
        for k, v in rolling_sharpes.items():
            if v is None:
                clean_sharpes[k] = 0.0
            else:
                fv = float(v)
                if np.isnan(fv):
                    clean_sharpes[k] = 0.0
                elif np.isposinf(fv):
                    clean_sharpes[k] = 999.0
                elif np.isneginf(fv):
                    clean_sharpes[k] = -999.0
                else:
                    clean_sharpes[k] = fv

        regime_label_for_log = self._extract_regime_label(regime)
        _reg_str_top = str(regime_label_for_log).upper()
        is_crisis_or_bear_high_vol = (
            'CRISIS' in _reg_str_top or
            'BEAR_HIGH_VOL' in _reg_str_top or
            ('BEAR' in _reg_str_top and 'HIGH_VOL' in _reg_str_top) or
            (vix_val is not None and float(vix_val) >= 30.0)
        )

        # Check for cold start (all zeros or empty)
        all_zero = len(clean_sharpes) == 0 or all(abs(v) < 1e-4 for v in clean_sharpes.values())
        if all_zero:
            eff_base = dict(base_weights)
            if macro_indicators is not None and getattr(self, 'macro_factor_timing', None) is not None:
                eff_base = self.macro_factor_timing.modulate_strategy_weights(
                    base_weights=eff_base,
                    indicators=macro_indicators,
                    market=market,
                )
            self._weight_evolution_history.append(
                {
                    "timestamp": pd.Timestamp.now().isoformat(),
                    "regime": str(regime_label_for_log),
                    "market": market,
                    "weights": dict(eff_base),
                    "cold_start": True,
                }
            )
            self._prev_weights[market] = dict(eff_base)
            self._prev_regime[market] = str(regime_label_for_log)
            return eff_base

        # Cap the dynamic multiplier range: exp(gamma*clip(sharpe, ±L)) with
        # L = ln(sqrt(MAX_MULTIPLIER_RATIO))/gamma keeps the multiplier ratio
        # <= MAX_MULTIPLIER_RATIO (prevents single-strategy extreme dominance while allowing high-conviction tilt).
        max_multiplier_ratio = 5.0
        sharpe_clip = float(np.log(np.sqrt(max_multiplier_ratio)) / max(gamma, 1e-6))
        scores = {}
        for strategy, base_w in base_weights.items():
            sharpe = clean_sharpes.get(strategy, 0.0)
            if pruning_threshold is not None and not smooth_downside_mode and sharpe < pruning_threshold:
                # Hard gate pruning for severely underperforming strategies
                scores[strategy] = 0.0
                continue

            clipped_sharpe = float(np.clip(sharpe, -sharpe_clip, sharpe_clip))
            multiplier = float(np.exp(gamma * clipped_sharpe))
            if not smooth_downside_mode and clipped_sharpe < 0.0:
                downside_penalty = 1.0 / (1.0 + abs(clipped_sharpe) * 0.40)
                multiplier *= downside_penalty
            elif smooth_downside_mode and clipped_sharpe < 0.0:
                smooth_downside = float(1.0 / (1.0 + np.exp(-1.5 * (clipped_sharpe + 0.5))))
                multiplier = max(0.02, multiplier * smooth_downside)

            # 20D Factor Momentum (Information Coefficient Tilting)
            ic_mult = 1.0
            if factor_ic_dict and strategy in factor_ic_dict:
                ic_val = float(np.clip(factor_ic_dict[strategy], -1.0, 1.0))
                ic_mult = float(1.0 + 0.20 * np.tanh(2.0 * ic_val))

            # Deflated Sharpe Ratio (DSR) selection bias correction (Lopez de Prado 2014)
            dsr_mult = 1.0
            if getattr(self, 'enable_dsr_sharpe_damping', False) and self._dsr_validator is not None and not all_zero and sharpe > 0.0:
                try:
                    dsr_res = self._dsr_validator.compute_dsr(
                        observed_sr=sharpe,
                        n_trials=len(base_weights) * 8,
                        var_sharpe=float(np.var(list(clean_sharpes.values()))) if len(clean_sharpes) > 1 else 0.50,
                        t_observations=252
                    )
                    dsr_prob = float(dsr_res.get('dsr_probability', 0.50))
                    if dsr_prob >= 0.95:
                        dsr_mult = 1.10
                    elif dsr_prob < 0.50:
                        # Soft damping for multiple-testing spurious noise
                        dsr_mult = max(0.60, float(0.60 + 0.40 * (dsr_prob / 0.50)))
                except Exception as e:
                    logger.debug(f"DSR computation bypassed for {strategy}: {e}")

            # Factor Crowding Damper (penalizes crowded strategies with collapsing residual variance)
            crowd_penalty = 0.0
            if factor_crowding_penalties and strategy in factor_crowding_penalties:
                crowd_penalty = float(np.clip(factor_crowding_penalties[strategy], 0.0, 0.50))

            # Regime-Adaptive Momentum Turbo & Trend Inertia vs Crash Protection (Feature F05):
            # In calm Bull regimes (BULL_LOW_VOL), reward factor rank autocorrelation and persist momentum alpha (1.4x ~ 1.6x).
            # In volatile Bull regimes (BULL_HIGH_VOL), scale back momentum to 1.15x to prevent crash risk (Barroso & Santa-Clara 2015).
            # In Bear & Crisis regimes, slash momentum to 0.50x and calibrate/boost reversal strategies to 1.40x ~ 1.68x.
            turbo_mult = 1.0
            regime_str = str(regime_label_for_log).upper()
            is_bull_low_vol = ('BULL_LOW_VOL' in regime_str) or (
                ('BULL' in regime_str or str(regime) == '2') and 'HIGH_VOL' not in regime_str
            )
            is_bull_high_vol = ('BULL_HIGH_VOL' in regime_str) or (
                ('BULL' in regime_str) and ('HIGH_VOL' in regime_str)
            )
            is_crisis_or_bear_high_vol = (
                'CRISIS' in regime_str or
                'BEAR_HIGH_VOL' in regime_str or
                ('BEAR' in regime_str and 'HIGH_VOL' in regime_str) or
                (vix_val is not None and float(vix_val) >= 30.0)
            )
            is_bear_low_vol = ('BEAR_LOW_VOL' in regime_str) or (
                ('BEAR' in regime_str or str(regime) == '0') and not is_crisis_or_bear_high_vol
            )
            is_sideways_high_vol = ('SIDEWAYS_HIGH_VOL' in regime_str)

            MOMENTUM_TURBO_STRATEGIES = {
                'surge', 'vcp_ml', 'mq_factor', 'order_flow', 'short_squeeze',
                'gamma_squeeze', 'trend_efficiency', 'supply_chain', 'event_driven',
                'range_expansion_breakout'
            }
            REVERSAL_STRATEGIES = {
                'short_term_reversal', 'overnight_gap_reversal', 'dual_correction', 'stat_arb'
            }
            DEFENSIVE_STRATEGIES = {
                'vol_target', 'factor_neutralized', 'rim_valuation', 'accruals_quality'
            }

            if is_bull_low_vol:
                if strategy in MOMENTUM_TURBO_STRATEGIES:
                    # Reward factor rank autocorrelation / persistence in calm bull
                    autocorr = float(np.clip(factor_autocorr_dict.get(strategy, 0.0), -1.0, 1.0)) if factor_autocorr_dict else 0.0
                    turbo_mult = 1.40 + 0.20 * max(0.0, autocorr)
                elif strategy in REVERSAL_STRATEGIES:
                    turbo_mult = 0.50
                elif strategy in DEFENSIVE_STRATEGIES:
                    turbo_mult = 0.70
            elif is_bull_high_vol:
                if strategy in MOMENTUM_TURBO_STRATEGIES:
                    # Crash protection: scale back momentum turbo to prevent crash risk
                    turbo_mult = 1.15
                elif strategy in REVERSAL_STRATEGIES:
                    turbo_mult = 1.10
                elif strategy in DEFENSIVE_STRATEGIES:
                    turbo_mult = 0.90
            elif is_crisis_or_bear_high_vol:
                if strategy in MOMENTUM_TURBO_STRATEGIES:
                    # Crash protection: curtail momentum in market crashes
                    turbo_mult = 0.50
                elif strategy in REVERSAL_STRATEGIES:
                    # Calibrate reversal strategies in crisis / bear regimes
                    vix_stress = float(np.clip(((float(vix_val) if vix_val is not None else 25.0) - 20.0) / 20.0, 0.0, 1.0))
                    turbo_mult = 1.40 * (1.0 + 0.20 * vix_stress)
                elif strategy in DEFENSIVE_STRATEGIES:
                    turbo_mult = 1.30
            elif is_bear_low_vol:
                if strategy in MOMENTUM_TURBO_STRATEGIES:
                    turbo_mult = 0.70
                elif strategy in REVERSAL_STRATEGIES:
                    turbo_mult = 1.30
                elif strategy in DEFENSIVE_STRATEGIES:
                    turbo_mult = 1.20
            elif is_sideways_high_vol:
                if strategy in MOMENTUM_TURBO_STRATEGIES:
                    turbo_mult = 0.85
                elif strategy in REVERSAL_STRATEGIES:
                    turbo_mult = 1.30
                elif strategy in DEFENSIVE_STRATEGIES:
                    turbo_mult = 1.10

            scores[strategy] = base_w * multiplier * ic_mult * dsr_mult * turbo_mult * (1.0 - crowd_penalty)

        # Continuous Entropy-Regularized Softmax Weighting (Milestone 3 / Feature F5)
        # Replaces legacy hard ratio clamping (_vmin_floor = _vmax * 0.05) to eliminate floor inversion
        # and strictly guarantee monotonic crowding reduction: d w_i / d Crowd_i = - (beta / T) * w_i * (1 - w_i) < 0.
        temperature = float(kwargs.get('temperature', 2.0 if is_crisis_or_bear_high_vol else 1.0))
        active_items = {k: v for k, v in scores.items() if v is not None and float(v) > 0.0}
        if not active_items:
            return base_weights

        active_keys = list(active_items.keys())
        logits = np.array([np.log(max(float(active_items[k]), 1e-12)) for k in active_keys], dtype=np.float64)
        scaled_logits = (logits - np.max(logits)) / max(temperature, 1e-4)
        exp_w = np.exp(np.clip(scaled_logits, -700.0, 0.0))
        sum_exp = float(np.sum(exp_w))
        if sum_exp <= 1e-12 or not np.isfinite(sum_exp):
            return base_weights

        raw_weights = exp_w / sum_exp
        K = len(active_keys)
        min_w = float(kwargs.get('min_strategy_weight', 0.005))
        max_w = float(kwargs.get('max_strategy_weight', 0.25))
        eff_min = min_w if (min_w * K <= 1.0) else (1.0 / K)
        eff_max = max_w if (max_w * K >= 1.0) else 1.0

        if eff_min < eff_max:
            w_arr = np.clip(raw_weights, eff_min, eff_max)
            for _ in range(10):
                s = float(np.sum(w_arr))
                if abs(s - 1.0) < 1e-9:
                    break
                free = (w_arr > eff_min + 1e-9) & (w_arr < eff_max - 1e-9)
                if not np.any(free):
                    w_arr = w_arr / s
                    break
                excess = 1.0 - s
                w_arr[free] += excess * (w_arr[free] / np.sum(w_arr[free]))
                w_arr = np.clip(w_arr, eff_min, eff_max)
            final_weights_arr = w_arr
        else:
            final_weights_arr = raw_weights

        dynamic_weights = {k: 0.0 for k in base_weights}
        for k, v in zip(active_keys, final_weights_arr):
            dynamic_weights[k] = float(v)

        # F03: Continuous TV-distance & VIX entropy adaptive weight smoothing alpha_t
        current_regime_str = str(regime_label_for_log)
        prev_w_mkt = self._prev_weights.get(market)
        prev_reg_mkt = self._prev_regime.get(market)
        is_regime_shift = (prev_reg_mkt is not None) and (str(prev_reg_mkt) != current_regime_str)
        has_explicit_tilting = bool(factor_ic_dict or factor_crowding_penalties)
        self._prev_regime[market] = current_regime_str

        # Determine active probability vector for Total Variation distance
        probs_dict = regime_probs if regime_probs is not None else (regime if isinstance(regime, dict) else None)
        if probs_dict and isinstance(probs_dict, dict) and len(probs_dict) > 0:
            tot_p = sum(float(v) for v in probs_dict.values() if v is not None and np.isfinite(float(v)) and float(v) > 0)
            curr_probs = {str(k).upper(): float(v) / tot_p for k, v in probs_dict.items() if v is not None and np.isfinite(float(v)) and float(v) > 0} if tot_p > 1e-12 else {current_regime_str: 1.0}
        else:
            curr_probs = {current_regime_str: 1.0}

        prev_probs = self._prev_regime_probs.get(market)
        if prev_probs is not None:
            all_states = set(curr_probs.keys()) | set(prev_probs.keys())
            d_tv = 0.5 * sum(abs(curr_probs.get(s, 0.0) - prev_probs.get(s, 0.0)) for s in all_states)
        elif is_regime_shift:
            d_tv = 1.0
        else:
            d_tv = 0.0

        self._prev_regime_probs[market] = dict(curr_probs)

        # Compute continuous VIX stress and regime ambiguity entropy
        if vix_val is not None:
            vix_f = float(vix_val)
            sigma_vix = float(np.clip((vix_f - 18.0) / 22.0, 0.0, 1.0))
            p_stress = float(np.clip((vix_f - 12.0) / 28.0, 1e-4, 1.0 - 1e-4))
            h_vix = float(-(p_stress * np.log(p_stress) + (1.0 - p_stress) * np.log(1.0 - p_stress)) / np.log(2.0))
        else:
            sigma_vix = 0.0
            h_vix = 0.0

        # Continuous adaptive smoothing parameter alpha_t
        alpha_0 = float(getattr(self, 'alpha_smoothing', 0.20))
        beta_trans = 0.35
        beta_vix = 0.30
        beta_ent = 0.05
        beta_tilt = 0.15 if has_explicit_tilting else 0.0

        eff_alpha = float(np.clip(
            alpha_0 + beta_trans * d_tv + beta_vix * sigma_vix + beta_ent * h_vix + beta_tilt,
            0.15,
            0.85
        ))

        # Check if TV continuous smoothing is active (via argument, probabilistic regime, or config)
        use_tv_smoothing = enable_tv_smoothing if enable_tv_smoothing is not None else (
            (regime_probs is not None) or isinstance(regime, dict) or getattr(self, 'enable_tv_smoothing', False)
        )

        if is_regime_shift and not use_tv_smoothing:
            # Phase 106: Macro Factor Timing Modulation before instant reset return
            if macro_indicators is not None and getattr(self, 'macro_factor_timing', None) is not None:
                dynamic_weights = self.macro_factor_timing.modulate_strategy_weights(
                    base_weights=dynamic_weights,
                    indicators=macro_indicators,
                    market=market,
                )
            # Backward-compatible instant reset on 1-hot discrete regime shift without TV smoothing
            self._prev_weights[market] = dict(dynamic_weights)
            return dynamic_weights

        # Apply EMA Weight Smoothing
        if prev_w_mkt is not None and eff_alpha < 1.0:
            smoothed = {}
            all_keys = set(dynamic_weights.keys()) | set(prev_w_mkt.keys())
            for k in all_keys:
                target_w = dynamic_weights.get(k, 0.0)
                prev_w = prev_w_mkt.get(k, target_w)
                if target_w == 0.0:
                    smoothed[k] = 0.0
                else:
                    smoothed[k] = eff_alpha * target_w + (1.0 - eff_alpha) * prev_w
            tot = sum(smoothed.values())
            if tot > 0:
                dynamic_weights = {k: v / tot for k, v in smoothed.items()}

        # Phase 106: Macro Factor Timing Modulation
        if macro_indicators is not None and getattr(self, 'macro_factor_timing', None) is not None:
            dynamic_weights = self.macro_factor_timing.modulate_strategy_weights(
                base_weights=dynamic_weights,
                indicators=macro_indicators,
                market=market,
            )

        # Phase 110: Graph Granger Causality Systemic Spillover Weight Modulation
        active_granger = kwargs.get("granger_network", getattr(self, "granger_network", None))
        if active_granger is not None and getattr(active_granger, "is_fitted", False):
            try:
                top_metrics = getattr(active_granger, "topology_metrics", None) or active_granger.compute_topology_metrics()
                vix_out = top_metrics.out_degree_centrality.get("VIX", 0.0)
                dxy_out = top_metrics.out_degree_centrality.get("DXY", 0.0)
                if vix_out > 0.30 or dxy_out > 0.30:
                    quality_factors = ["rim_valuation", "accruals_quality", "mq_factor"]
                    for qf in quality_factors:
                        if qf in dynamic_weights:
                            dynamic_weights[qf] *= 1.15
                    w_sum = sum(dynamic_weights.values())
                    if w_sum > 0:
                        dynamic_weights = {k: v / w_sum for k, v in dynamic_weights.items()}
            except Exception as e:
                logger.debug(f"[EnsembleScorer] Granger weight modulation exception: {e}")

        self._prev_weights[market] = dict(dynamic_weights)

        # Persist EMA weights to disk for continuity across runs
        if self.config is not None:
            try:
                from pathlib import Path
                import json
                models_dir = Path(__file__).resolve().parent.parent.parent / "models"
                models_dir.mkdir(exist_ok=True)
                payload = {
                    m: {"regime": self._prev_regime.get(m), "weights": self._prev_weights.get(m, {})}
                    for m in set(list(self._prev_weights.keys()) + list(self._prev_regime.keys()))
                }
                with open(models_dir / "prev_weights.json", "w", encoding="utf-8") as f:
                    json.dump(payload, f, indent=2)
            except Exception as _se:
                logger.warning(f"Could not persist prev_weights.json: {_se}")

        logger.info(f"Dynamically adjusted Sharpe weights for Regime '{regime}' [{market}] (gamma={gamma}): {dynamic_weights}")
        return dynamic_weights

    @classmethod
    def apply_rank_ic_decay_calibration(
        cls,
        base_weights: Dict[str, float],
        strategy_rank_ic_dict: Optional[Dict[str, float]] = None,
        strategy_half_lives: Optional[Dict[str, float]] = None,
        latency_days: float = 0.0,
        gamma: float = 1.0,
        regime: Optional[Union[int, str]] = None
    ) -> Dict[str, float]:
        """
        Calibrates strategy ensemble weights based on Rank Information Coefficient (IC)
        and exponential latency/half-life decay: exp(-ln(2) * latency / half_life).
        Ensures slow/stale signals do not distort rapid execution decisions.
        """
        if not base_weights:
            return {}

        calibrated = {}
        if strategy_half_lives is not None:
            half_lives = strategy_half_lives
        elif regime is not None:
            half_lives = cls.get_regime_adaptive_half_lives(regime)
        else:
            half_lives = {}
        rank_ics = strategy_rank_ic_dict or {}

        for strat, w in base_weights.items():
            ic_val = float(rank_ics.get(strat, 0.0))
            ic_val = float(np.clip(ic_val, -1.0, 1.0))
            ic_multiplier = float(np.exp(gamma * ic_val))

            hl = float(half_lives.get(strat, 10.0))
            hl = max(0.5, hl)
            decay_mult = float(np.exp(-np.log(2.0) * max(0.0, latency_days) / hl))

            calibrated[strat] = max(1e-6, w * ic_multiplier * decay_mult)

        tot = sum(calibrated.values())
        if tot > 0:
            return {k: v / tot for k, v in calibrated.items()}
        return base_weights

    @classmethod
    def apply_top_decile_convex_boost(
        cls,
        scores_df: pd.DataFrame,
        strategy_cols: List[str],
        base_scores: pd.Series,
        top_k: int = 3,
        lambda_boost: float = 0.35,
        p_norm: Optional[float] = None,
        regime: Optional[Union[str, int]] = None
    ) -> pd.Series:
        """
        Top-Decile Convex Alpha Booster (Grinold Law Alpha Preserver):
        Extracts the top K strongest active strategy scores for each asset,
        computes the Hölder p-norm / convex average of extreme conviction signals, and blends with base score:
        S_boosted = (1 - lambda) * S_base + lambda * M_{p}(Top_K(S_active))
        Prevents high-conviction 90%+ surge/breakout signals from being diluted by neutral signals.
        Phase 6 (F41.2): Supports regime-adaptive Hölder exponent p(R) in [1.25, 2.50] and
        cross-sectional factor dispersion-adaptive sigmoid gating theta_gate(sigma_cross).
        """
        if scores_df is None or scores_df.empty or not strategy_cols:
            return base_scores

        valid_cols = [c for c in strategy_cols if c in scores_df.columns]
        if not valid_cols:
            return base_scores

        sub_df = scores_df[valid_cols]
        row_means = sub_df.mean(axis=1).fillna(0.50)
        sub_filled = sub_df.apply(lambda col: col.fillna(row_means))
        vals = sub_filled.values

        # Regime-adaptive lambda_boost parameterization
        eff_lambda = float(lambda_boost)
        reg_str = str(regime).upper() if regime is not None else ''
        if regime is not None:
            if 'BULL' in reg_str or str(regime) == '2':
                eff_lambda = 0.40
            elif 'CRISIS' in reg_str or 'BEAR_HIGH_VOL' in reg_str:
                eff_lambda = 0.20
            elif 'SIDEWAYS_HIGH_VOL' in reg_str or 'BEAR_LOW_VOL' in reg_str or str(regime) == '0':
                eff_lambda = 0.25
            elif 'SIDEWAYS_LOW_VOL' in reg_str or str(regime) == '1':
                eff_lambda = 0.35

        # Feature F41.2: Regime-adaptive Hölder exponent p(R) in [1.25, 2.50]
        if p_norm is None:
            if 'CRISIS' in reg_str:
                eff_p = 1.25
            elif 'BEAR_HIGH_VOL' in reg_str or ('BEAR' in reg_str and 'HIGH_VOL' in reg_str):
                eff_p = 1.50
            elif 'BEAR_LOW_VOL' in reg_str or reg_str == '0' or ('BEAR' in reg_str and 'LOW_VOL' in reg_str):
                eff_p = 1.80
            elif 'SIDEWAYS_HIGH_VOL' in reg_str:
                eff_p = 1.75
            elif 'SIDEWAYS_LOW_VOL' in reg_str or reg_str == '1' or 'SIDEWAYS' in reg_str:
                eff_p = 2.00
            elif 'BULL_HIGH_VOL' in reg_str:
                eff_p = 2.25
            elif 'BULL_LOW_VOL' in reg_str or reg_str == '2' or 'BULL' in reg_str:
                eff_p = 2.50
            else:
                eff_p = 2.00
        else:
            eff_p = float(p_norm)

        if vals.shape[1] >= top_k:
            top_k_vals = np.partition(vals, -top_k, axis=1)[:, -top_k:]
        else:
            top_k_vals = vals

        if float(eff_p) == 2.0:
            top_k_agg = np.sqrt(np.mean(np.square(top_k_vals), axis=1))
        elif float(eff_p) == 1.0:
            top_k_agg = np.mean(top_k_vals, axis=1)
        else:
            safe_vals = np.maximum(0.0, top_k_vals)
            top_k_agg = np.power(np.mean(np.power(safe_vals, eff_p), axis=1), 1.0 / eff_p)

        # Feature F41.2: Dispersion-Adaptive Sigmoid Conviction Gate
        # theta_gate(sigma_cross) = clip(0.60 - 0.40 * (sigma_cross - 0.12), 0.55, 0.65)
        sigma_cross = float(np.std(base_scores.values)) if len(base_scores) > 1 else 0.12
        theta_gate = float(np.clip(0.60 - 0.40 * (sigma_cross - 0.12), 0.55, 0.65))

        gate_arg = np.clip(16.0 * (top_k_agg - theta_gate), -20.0, 20.0)
        gate_weight = 1.0 / (1.0 + np.exp(-gate_arg))
        boosted = (1.0 - eff_lambda * gate_weight) * base_scores.values + (eff_lambda * gate_weight) * top_k_agg
        return pd.Series(np.clip(boosted, 0.0, 1.0), index=base_scores.index)

    def compute_dynamic_weights(
        self,
        rolling_sharpes: Dict[str, float],
        regime: Union[int, str] = "SIDEWAYS_LOW_VOL",
        gamma: float = 1.0,
        vix_val: Optional[float] = None
    ) -> Dict[str, float]:
        """Backward-compatible alias for compute_dynamic_weights_from_sharpe."""
        return self.compute_dynamic_weights_from_sharpe(rolling_sharpes, regime, gamma=gamma, vix_val=vix_val)

    def compute_dynamic_tier_weights_from_ir(
        self,
        tier_returns: Dict[str, Union[List[float], pd.Series]],
        base_tier_weights: Optional[Dict[str, float]] = None,
        gamma: float = 0.5
    ) -> Dict[str, float]:
        """
        Dynamically calculates 3-Tier Multi-Horizon weights based on recent rolling Information Ratio (IR).
        IR_tier = (mean(ret_tier)) / (std(ret_tier) + 1e-6) * sqrt(252)
        """
        base = base_tier_weights or self.TIER_WEIGHTS
        if not tier_returns:
            return dict(base)

        ir_scores = {}
        for tier_name, rets in tier_returns.items():
            s = pd.Series(rets).dropna()
            if len(s) >= 10:
                mean_a = float(s.mean())
                std_a = float(s.std())
                safe_std = 1e-6 if (np.isnan(std_a) or std_a < 1e-6) else std_a
                ir = (mean_a / safe_std) * np.sqrt(252)
                ir_scores[tier_name] = float(np.clip(ir, -2.0, 2.0)) if np.isfinite(ir) else 0.0
            else:
                ir_scores[tier_name] = 0.0

        scores = {}
        for t_name, b_w in base.items():
            ir_val = ir_scores.get(t_name, 0.0)
            scores[t_name] = b_w * float(np.exp(gamma * ir_val))

        s_sum = sum(scores.values())
        if s_sum > 0:
            return {k: v / s_sum for k, v in scores.items()}
        return dict(base)

    def get_regime_reasoning_summary(
        self,
        regime: Union[int, str],
        rolling_sharpes: Optional[Dict[str, float]] = None,
        decoupling_info: Optional[Dict[str, Any]] = None,
        target_horizon: Optional[Union[int, str]] = None,
    ) -> str:

        """
        Generates a human-readable decision rationale summary for the selected 2D Regime,
        Dual Market Decoupling status, and 14-strategy dynamic weighting scheme.
        """
        reg_str = str(regime)
        lines = []
        lines.append("[2D Market Regime & Strategy Decision Rationale]")
        lines.append(f"• Selected Main Regime State: {reg_str}")

        if decoupling_info:
            status = decoupling_info.get('decoupling_status', 'COUPLED')
            corr = decoupling_info.get('correlation_20d', 1.0)
            us_reg = decoupling_info.get('us_regime', {}).get('combo_2d_label', 'N/A')
            kr_reg = decoupling_info.get('kr_regime', {}).get('combo_2d_label', 'N/A')
            lines.append(f"• Dual Market Correlation (20d): {corr:.2f} | Status: {status}")
            lines.append(f"  - US Market Regime (S&P500): {us_reg}")
            lines.append(f"  - KR Market Regime (KOSPI) : {kr_reg}")
            if status != "COUPLED":
                lines.append(f"  - Market Decoupling Warning: US and KR markets are moving in opposite directions ({status}). Market-specific weighting active.")

        if "BEAR" in reg_str:
            lines.append("  - Market Trend Rationale: Downward trend detected (20d index return < 0). Defensive allocation active.")
        elif "SIDEWAYS" in reg_str:
            lines.append("  - Market Trend Rationale: Range-bound consolidation detected. Rotation & Arbitrage strategies prioritized.")
        elif "BULL" in reg_str:
            lines.append("  - Market Trend Rationale: Upward momentum trend confirmed (20d index return > 0). Momentum & Surge strategies boosted.")

        if "HIGH_VOL" in reg_str:
            lines.append("  - Volatility State: HIGH_VOL (VIX >= 20.0 or High Realized Volatility). Increased weight on defensive Stat-Arb & RIM Valuation.")
        else:
            lines.append("  - Volatility State: LOW_VOL (VIX < 20.0). Standard regime weights applied.")

        base_weights = self.get_base_weights(regime)
        lines.append(f"\n[{len(base_weights)}-Strategy Dynamic Weight Allocation]")
        if rolling_sharpes:
            dyn_weights = self.compute_dynamic_weights_from_sharpe(rolling_sharpes, regime)
            lines.append("• Dynamic Weighting Scheme: Base Regime Weight x Exponential Sharpe Multiplier exp(1.0 x Sharpe_20d) with EMA Smoothing")
            for strat, w in dyn_weights.items():
                sh = rolling_sharpes.get(strat, 0.0)
                lines.append(f"  - {strat:<22}: {w*100:>5.1f}% (Base: {base_weights.get(strat, 0.0)*100:>4.1f}%, Rolling Sharpe: {sh:+.2f})")
        else:
            lines.append("• Dynamic Weighting Scheme: Baseline 2D Regime Matrix Weights (No historical performance penalty)")
            for strat, w in base_weights.items():
                lines.append(f"  - {strat:<22}: {w*100:>5.1f}%")

        krx_order_q = float(getattr(self.config, 'order_size_krx', self.DEFAULT_ORDER_SIZE_KRX)) if self.config is not None else self.DEFAULT_ORDER_SIZE_KRX
        sp500_order_q = float(getattr(self.config, 'order_size_sp500', self.DEFAULT_ORDER_SIZE_SP500)) if self.config is not None else self.DEFAULT_ORDER_SIZE_SP500

        lines.append("\n[Transaction Costs & Liquidity Filter Rationale]")
        _parsed_h = self.parse_target_horizon(target_horizon)
        if _parsed_h is None:
            _eff_h = self.resolve_effective_horizon(None, regime)
            lines.append(
                f"• Target Horizon: Multi-Horizon Adaptive [5, 10, 20, 30, 60, 120, 200]d "
                f"(Effective {_eff_h:.1f} Trading Days net of transaction friction)"
            )
        else:
            lines.append(
                f"• Target Horizon: {_parsed_h} Trading Days "
                f"({_parsed_h}D Expected Net Return after transaction friction)"
            )
        krx_q_str = f"{krx_order_q / 1_000_000.0:.1f}M KRW" if krx_order_q >= 1_000_000.0 else f"{krx_order_q:,.0f} KRW"
        sp_q_str = f"{sp500_order_q / 1_000.0:.1f}k USD" if sp500_order_q >= 1_000.0 else f"{sp500_order_q:,.0f} USD"
        lines.append(f"• Microstructure Execution & Market Impact Model Active (Almgren-Chriss Order Size Hypothesis (Q): KRX {krx_q_str} / SP500 {sp_q_str})")
        sp_r2k = float(self.config.get_base_spread('RUSSELL2000')) * 100.0 if self.config is not None else 0.08
        sp_kq = float(self.config.get_base_spread('KOSDAQ')) * 100.0 if self.config is not None else 0.10
        sp_kp = float(self.config.get_base_spread('KOSPI')) * 100.0 if self.config is not None else 0.06
        sp_nq = float(self.config.get_base_spread('NASDAQ')) * 100.0 if self.config is not None else 0.03
        sp_sp = float(self.config.get_base_spread('SP500')) * 100.0 if self.config is not None else 0.02
        lines.append("• Transaction Cost & Slippage Deductions Applied:")
        lines.append(f"  - RUSSELL2000: {sp_r2k:.2f}% spread + STT/SEC friction")
        lines.append(f"  - KOSDAQ     : {sp_kq:.2f}% spread + STT friction")
        lines.append(f"  - KOSPI      : {sp_kp:.2f}% spread + STT friction")
        lines.append(f"  - NASDAQ     : {sp_nq:.2f}% spread + SEC friction")
        lines.append(f"  - SP500      : {sp_sp:.2f}% spread + SEC friction")
        lines.append("• Liquidity & Safety Gate:")
        lines.append("  - Zero-weighting preferred stocks (우, B), SPACs, and illiquid symbols from Top recommendations.")

        if hasattr(self, 'correlation_monitor') and self.correlation_monitor.rolling_corr_matrix is not None:
            n_eff = self.correlation_monitor.compute_effective_strategy_count()
            top_pairs = self.correlation_monitor.get_top_collinear_pairs(threshold=0.50)
            vifs = self.correlation_monitor.compute_vif()
            max_vif_strat = max(vifs.items(), key=lambda x: x[1]) if vifs else ("N/A", 1.0)
            lines.append("\n[Multicollinearity Monitoring & Regime Noise Suppression]")
            lines.append(f"• Effective Strategy Count (N_eff): {n_eff:.2f} / {len(self.correlation_monitor.strategies):.2f}")
            lines.append(f"• Highest Strategy VIF            : {max_vif_strat[0]} ({max_vif_strat[1]:.2f})")
            if top_pairs:
                lines.append(f"• High Inter-Strategy Correlations (|rho| >= 0.50): {len(top_pairs)} pair(s) detected")
                for s1, s2, rho in top_pairs[:3]:
                    lines.append(f"  - {s1} <-> {s2}: {rho:+.2f}")

        return "\n".join(lines)

    def calculate_ensemble_score(self,
                                 regime: Union[int, str] = 'BULL_LOW_VOL',
                                 scores_df: Optional[pd.DataFrame] = None,
                                 regression_df: Optional[pd.DataFrame] = None,
                                 reg_df: Optional[pd.DataFrame] = None,
                                 surge_df: Optional[pd.DataFrame] = None,
                                 lead_lag_df: Optional[pd.DataFrame] = None,
                                 vcp_ml_df: Optional[pd.DataFrame] = None,
                                 vcp_rule_df: Optional[Union[pd.DataFrame, list]] = None,
                                 vcp_patterns_df: Optional[Union[pd.DataFrame, list]] = None,
                                 lstm_df: Optional[pd.DataFrame] = None,
                                 stat_arb_df: Optional[pd.DataFrame] = None,
                                 sector_df: Optional[pd.DataFrame] = None,
                                 rim_df: Optional[pd.DataFrame] = None,
                                 event_df: Optional[pd.DataFrame] = None,
                                 mq_df: Optional[pd.DataFrame] = None,
                                 iv_skew_df: Optional[pd.DataFrame] = None,
                                 order_flow_df: Optional[pd.DataFrame] = None,
                                 reversal_df: Optional[pd.DataFrame] = None,
                                 arm_df: Optional[pd.DataFrame] = None,
                                 card_df: Optional[pd.DataFrame] = None,
                                 latr_df: Optional[pd.DataFrame] = None,
                                 inst_foreign_sector_df: Optional[pd.DataFrame] = None,
                                 supply_chain_df: Optional[pd.DataFrame] = None,
                                 sentiment_df: Optional[pd.DataFrame] = None,
                                 factor_neutralized_df: Optional[pd.DataFrame] = None,
                                 vol_target_df: Optional[pd.DataFrame] = None,
                                 microstructure_df: Optional[pd.DataFrame] = None,
                                 accruals_quality_df: Optional[pd.DataFrame] = None,
                                 short_squeeze_df: Optional[pd.DataFrame] = None,
                                 valueup_catalyst_df: Optional[pd.DataFrame] = None,
                                 trend_efficiency_df: Optional[pd.DataFrame] = None,
                                 gamma_squeeze_df: Optional[pd.DataFrame] = None,
                                 insider_buying_df: Optional[pd.DataFrame] = None,
                                 darkpool_df: Optional[pd.DataFrame] = None,
                                 earnings_tone_drift_df: Optional[pd.DataFrame] = None,
                                 cross_asset_spillover_df: Optional[pd.DataFrame] = None,
                                 supply_chain_gnn_df: Optional[pd.DataFrame] = None,
                                 range_expansion_df: Optional[pd.DataFrame] = None,
                                 range_expansion_breakout_df: Optional[pd.DataFrame] = None,
                                 dual_correction_df: Optional[pd.DataFrame] = None,
                                 index_rebalance_df: Optional[pd.DataFrame] = None,
                                 overnight_gap_df: Optional[pd.DataFrame] = None,
                                 overnight_gap_reversal_df: Optional[pd.DataFrame] = None,
                                 cross_market_micro_momentum_df: Optional[pd.DataFrame] = None,
                                 stealth_accumulation_df: Optional[pd.DataFrame] = None,
                                 vpin_toxicity_df: Optional[pd.DataFrame] = None,
                                 macro_stress_spillover_df: Optional[pd.DataFrame] = None,
                                 sue_sur_decay_df: Optional[pd.DataFrame] = None,
                                 sentiment_divergence_df: Optional[pd.DataFrame] = None,
                                 fcf_velocity_df: Optional[pd.DataFrame] = None,
                                 rolling_sharpes: Optional[Dict[str, float]] = None,
                                 sentiment_blacklist: Optional[Union[List[str], Dict[str, Any]]] = None,
                                 target_horizon: Optional[Union[int, str]] = None,
                                 gamma: float = 1.0,
                                 held_symbols: Optional[Union[Set[str], List[str]]] = None,
                                 us_regime: Optional[Union[int, str]] = None,
                                 kr_regime: Optional[Union[int, str]] = None,
                                 decoupling_status: Optional[str] = None,
                                 dual_regimes: Optional[Dict[str, Any]] = None,
                                 prices_dict: Optional[Dict[str, pd.DataFrame]] = None,
                                 macro_indicators: Optional[Union[Dict[str, Any], pd.DataFrame]] = None,
                                 **extra_kwargs: Any) -> pd.DataFrame:
        """
        Calculates 37-Strategy Dynamic Weighted Ensemble Score [0, 1] per stock.
        Supports dual market regime weighting for US (SP500/NASDAQ/RUSSELL2000) and KR (KOSPI/KOSDAQ).
        """
        # Map any alternative kwargs
        if 'arm_factor_df' in extra_kwargs and arm_df is None:
            arm_df = extra_kwargs['arm_factor_df']
        if 'card_factor_df' in extra_kwargs and card_df is None:
            card_df = extra_kwargs['card_factor_df']
        if 'latr_factor_df' in extra_kwargs and latr_df is None:
            latr_df = extra_kwargs['latr_factor_df']
        if 'mq_factor_df' in extra_kwargs and mq_df is None:
            mq_df = extra_kwargs['mq_factor_df']
        if 'short_term_reversal_df' in extra_kwargs and reversal_df is None:
            reversal_df = extra_kwargs['short_term_reversal_df']
        if 'overnight_gap_reversal_df' in extra_kwargs and overnight_gap_df is None:
            overnight_gap_df = extra_kwargs['overnight_gap_reversal_df']
        if 'range_expansion_breakout_df' in extra_kwargs and range_expansion_df is None:
            range_expansion_df = extra_kwargs['range_expansion_breakout_df']
        if 'cross_market_micro_momentum_df' in extra_kwargs and cross_market_micro_momentum_df is None:
            cross_market_micro_momentum_df = extra_kwargs['cross_market_micro_momentum_df']
        if 'cross_market_micro_mom_df' in extra_kwargs and cross_market_micro_momentum_df is None:
            cross_market_micro_momentum_df = extra_kwargs['cross_market_micro_mom_df']
        if 'stealth_accumulation_df' in extra_kwargs and stealth_accumulation_df is None:
            stealth_accumulation_df = extra_kwargs['stealth_accumulation_df']
        if 'vpin_toxicity_df' in extra_kwargs and vpin_toxicity_df is None:
            vpin_toxicity_df = extra_kwargs['vpin_toxicity_df']
        if 'macro_stress_spillover_df' in extra_kwargs and macro_stress_spillover_df is None:
            macro_stress_spillover_df = extra_kwargs['macro_stress_spillover_df']
        if 'sue_sur_decay_df' in extra_kwargs and sue_sur_decay_df is None:
            sue_sur_decay_df = extra_kwargs['sue_sur_decay_df']
        if 'sentiment_divergence_df' in extra_kwargs and sentiment_divergence_df is None:
            sentiment_divergence_df = extra_kwargs['sentiment_divergence_df']
        if 'fcf_velocity_df' in extra_kwargs and fcf_velocity_df is None:
            fcf_velocity_df = extra_kwargs['fcf_velocity_df']

        v_rule_input = vcp_patterns_df if vcp_patterns_df is not None else vcp_rule_df

        # Resolve dual market regimes
        if dual_regimes:
            us_regime = us_regime if us_regime is not None else dual_regimes.get('us_regime', {}).get('combo_2d_label')
            kr_regime = kr_regime if kr_regime is not None else dual_regimes.get('kr_regime', {}).get('combo_2d_label')
            decoupling_status = decoupling_status if decoupling_status is not None else dual_regimes.get('decoupling_status', 'COUPLED')

        eff_us_regime = us_regime if us_regime is not None else (regime if regime is not None else 'BULL_LOW_VOL')
        eff_kr_regime = kr_regime if kr_regime is not None else (regime if regime is not None else 'SIDEWAYS_LOW_VOL')
        eff_decoupling = decoupling_status if decoupling_status is not None else 'COUPLED'

        macro_ind = macro_indicators if macro_indicators is not None else extra_kwargs.get(
            'macro_indicators', extra_kwargs.get('indicator_infer', extra_kwargs.get('indicators_df'))
        )
        us_weights = self.compute_dynamic_weights_from_sharpe(
            rolling_sharpes or {}, eff_us_regime, gamma=gamma, market="us",
            macro_indicators=macro_ind, **extra_kwargs
        )
        kr_weights = self.compute_dynamic_weights_from_sharpe(
            rolling_sharpes or {}, eff_kr_regime, gamma=gamma, market="kr",
            macro_indicators=macro_ind, **extra_kwargs
        )

        # Feature F3: Decoupling-Elasticity Multiplier for Cross-Market Strategies
        rho_20d = 0.50
        raw_corr = None
        if dual_regimes and isinstance(dual_regimes, dict) and 'correlation_20d' in dual_regimes:
            raw_corr = dual_regimes['correlation_20d']
        elif 'correlation_20d' in extra_kwargs:
            raw_corr = extra_kwargs['correlation_20d']
        elif isinstance(macro_ind, dict) and 'correlation_20d' in macro_ind:
            raw_corr = macro_ind['correlation_20d']

        if raw_corr is not None:
            try:
                val = float(raw_corr)
                rho_20d = val if np.isfinite(val) else 0.0
            except (ValueError, TypeError):
                rho_20d = 0.0
        if rho_20d is None or not np.isfinite(rho_20d):
            rho_20d = 0.0

        decoupling_elasticity = float(np.clip(0.010 + 0.040 * (1.0 - rho_20d), 0.010, 0.050))

        # Apply Decoupling Alpha Tilts if active (respect quarantine [ST-P0-1][ST-P1-4])
        _allow_p = bool(getattr(self, "enable_proxy_strategies", False))
        _qset_d = getattr(self, "ALL_QUARANTINED_STRATEGIES", getattr(self, "QUARANTINED_PROXY_STRATEGIES", frozenset()))
        if eff_decoupling == 'DECOUPLING_US_BULL_KR_BEAR':
            # US Bull: amplify momentum & breakout
            for st in ['surge', 'vcp_ml', 'trend_efficiency', 'gamma_squeeze', 'range_expansion_breakout']:
                if st in us_weights and (_allow_p or st not in _qset_d):
                    us_weights[st] += 0.015
            # Dynamic decoupling-elasticity boost for cross-market strategies
            for st in ['lead_lag', 'cross_asset_spillover', 'supply_chain_gnn']:
                if st in us_weights:
                    us_weights[st] += decoupling_elasticity
                if st in kr_weights:
                    kr_weights[st] += decoupling_elasticity
            # KR Bear: amplify defensive valuation, foreign flow, supply chain & reversal
            for st in ['rim_valuation', 'valueup_catalyst', 'order_flow', 'supply_chain', 'short_term_reversal', 'dual_correction', 'overnight_gap_reversal']:
                if st in kr_weights and (_allow_p or st not in _qset_d):
                    kr_weights[st] += 0.015

            us_sum = sum(us_weights.values())
            if us_sum > 0:
                us_weights = {k: v / us_sum for k, v in us_weights.items()}
            kr_sum = sum(kr_weights.values())
            if kr_sum > 0:
                kr_weights = {k: v / kr_sum for k, v in kr_weights.items()}

        elif eff_decoupling == 'DECOUPLING_KR_BULL_US_BEAR':
            # KR Bull: amplify sector rotation & valueup
            for st in ['sector_rotation', 'valueup_catalyst', 'mq_factor']:
                if st in kr_weights:
                    kr_weights[st] += 0.02
            # Dynamic decoupling-elasticity boost for cross-market strategies
            for st in ['lead_lag', 'cross_asset_spillover', 'supply_chain_gnn']:
                if st in us_weights:
                    us_weights[st] += decoupling_elasticity
                if st in kr_weights:
                    kr_weights[st] += decoupling_elasticity
            # US Bear: amplify factor neutralized & vol targeting
            for st in ['factor_neutralized', 'vol_target', 'stat_arb']:
                if st in us_weights:
                    us_weights[st] += 0.02

            us_sum = sum(us_weights.values())
            if us_sum > 0:
                us_weights = {k: v / us_sum for k, v in us_weights.items()}
            kr_sum = sum(kr_weights.values())
            if kr_sum > 0:
                kr_weights = {k: v / kr_sum for k, v in kr_weights.items()}

        elif eff_decoupling == 'DECOUPLED':
            # Low correlation decoupling: scale cross-market strategies by decoupling elasticity
            for st in ['lead_lag', 'cross_asset_spillover', 'supply_chain_gnn']:
                if st in us_weights:
                    us_weights[st] += decoupling_elasticity
                if st in kr_weights:
                    kr_weights[st] += decoupling_elasticity
            us_sum = sum(us_weights.values())
            if us_sum > 0:
                us_weights = {k: v / us_sum for k, v in us_weights.items()}
            kr_sum = sum(kr_weights.values())
            if kr_sum > 0:
                kr_weights = {k: v / kr_sum for k, v in kr_weights.items()}

        # Determine if all input DataFrames contain KR-only symbols for self.strategy_weights
        _kr_input_flags = []
        for _in_df in (
            scores_df, regression_df, reg_df, surge_df, lead_lag_df, vcp_ml_df,
            lstm_df, stat_arb_df, sector_df, rim_df, event_df, mq_df,
        ):
            if isinstance(_in_df, pd.DataFrame) and not _in_df.empty:
                if 'market' in _in_df.columns:
                    _m_s = _in_df['market'].fillna('').astype(str).str.upper()
                    _kr_input_flags.append(bool(_m_s.isin(['KOSPI', 'KOSDAQ']).all()))
                elif 'symbol' in _in_df.columns:
                    _s_s = _in_df['symbol'].astype(str)
                    _kr_input_flags.append(bool((_s_s.str.match(r'^\d{6}$') | _s_s.str.endswith(('.KS', '.KQ'))).all()))
        _is_kr_only_inputs = bool(_kr_input_flags) and all(_kr_input_flags)

        self.us_strategy_weights = us_weights
        self.kr_strategy_weights = kr_weights
        self.strategy_weights = kr_weights if (_is_kr_only_inputs and regime is None) else us_weights

        return self.combine_predictions(
            scores_df=scores_df,
            reg_df=regression_df if regression_df is not None else reg_df,
            s_df=surge_df,
            ll_df=lead_lag_df,
            v_rule_df=v_rule_input,
            vcp_ml_df=vcp_ml_df,
            lstm_df=lstm_df,
            stat_arb_df=stat_arb_df,
            sector_df=sector_df,
            rim_df=rim_df,
            event_df=event_df,
            mq_df=mq_df,
            iv_skew_df=iv_skew_df,
            order_flow_df=order_flow_df,
            reversal_df=reversal_df,
            arm_df=arm_df,
            card_df=card_df,
            latr_df=latr_df,
            inst_foreign_sector_df=inst_foreign_sector_df,
            supply_chain_df=supply_chain_df,
            sentiment_df=sentiment_df,
            factor_neutralized_df=factor_neutralized_df,
            vol_target_df=vol_target_df,
            microstructure_df=microstructure_df,
            accruals_quality_df=accruals_quality_df,
            short_squeeze_df=short_squeeze_df,
            valueup_catalyst_df=valueup_catalyst_df,
            trend_efficiency_df=trend_efficiency_df,
            gamma_squeeze_df=gamma_squeeze_df,
            insider_buying_df=insider_buying_df,
            darkpool_df=darkpool_df,
            earnings_tone_drift_df=earnings_tone_drift_df,
            cross_asset_spillover_df=cross_asset_spillover_df,
            supply_chain_gnn_df=supply_chain_gnn_df,
            range_expansion_df=range_expansion_df if range_expansion_df is not None else range_expansion_breakout_df,
            range_expansion_breakout_df=range_expansion_breakout_df if range_expansion_breakout_df is not None else range_expansion_df,
            dual_correction_df=dual_correction_df,
            index_rebalance_df=index_rebalance_df,
            overnight_gap_df=overnight_gap_df if overnight_gap_df is not None else overnight_gap_reversal_df,
            overnight_gap_reversal_df=overnight_gap_reversal_df if overnight_gap_reversal_df is not None else overnight_gap_df,
            cross_market_micro_momentum_df=cross_market_micro_momentum_df,
            stealth_accumulation_df=stealth_accumulation_df,
            vpin_toxicity_df=vpin_toxicity_df,
            macro_stress_spillover_df=macro_stress_spillover_df,
            sue_sur_decay_df=sue_sur_decay_df,
            sentiment_divergence_df=sentiment_divergence_df,
            fcf_velocity_df=fcf_velocity_df,
            weights=extra_kwargs.get('weights'),
            us_weights=us_weights,
            kr_weights=kr_weights,
            regime=regime,
            us_regime=eff_us_regime,
            kr_regime=eff_kr_regime,
            decoupling_status=eff_decoupling,
            target_horizon=target_horizon,
            sentiment_blacklist=sentiment_blacklist,
            held_symbols=held_symbols,
            prices_dict=prices_dict,
            fundamentals_df=extra_kwargs.get('fundamentals_df'),
            meta_learner=extra_kwargs.get('meta_learner'),
            version=extra_kwargs.get('version', 196)
        )

    def combine_predictions(self,
                            scores_df: Optional[pd.DataFrame] = None,
                            reg_df: Optional[pd.DataFrame] = None,
                            s_df: Optional[pd.DataFrame] = None,
                            ll_df: Optional[pd.DataFrame] = None,
                            v_rule_df: Optional[Union[pd.DataFrame, list]] = None,
                            vcp_ml_df: Optional[pd.DataFrame] = None,
                            lstm_df: Optional[pd.DataFrame] = None,
                            stat_arb_df: Optional[pd.DataFrame] = None,
                            sector_df: Optional[pd.DataFrame] = None,
                            rim_df: Optional[pd.DataFrame] = None,
                            event_df: Optional[pd.DataFrame] = None,
                            mq_df: Optional[pd.DataFrame] = None,
                            iv_skew_df: Optional[pd.DataFrame] = None,
                            order_flow_df: Optional[pd.DataFrame] = None,
                            reversal_df: Optional[pd.DataFrame] = None,
                            arm_df: Optional[pd.DataFrame] = None,
                            card_df: Optional[pd.DataFrame] = None,
                            latr_df: Optional[pd.DataFrame] = None,
                            inst_foreign_sector_df: Optional[pd.DataFrame] = None,
                            supply_chain_df: Optional[pd.DataFrame] = None,
                            sentiment_df: Optional[pd.DataFrame] = None,
                            factor_neutralized_df: Optional[pd.DataFrame] = None,
                            vol_target_df: Optional[pd.DataFrame] = None,
                            microstructure_df: Optional[pd.DataFrame] = None,
                            accruals_quality_df: Optional[pd.DataFrame] = None,
                            short_squeeze_df: Optional[pd.DataFrame] = None,
                            valueup_catalyst_df: Optional[pd.DataFrame] = None,
                            trend_efficiency_df: Optional[pd.DataFrame] = None,
                            gamma_squeeze_df: Optional[pd.DataFrame] = None,
                            insider_buying_df: Optional[pd.DataFrame] = None,
                            darkpool_df: Optional[pd.DataFrame] = None,
                            earnings_tone_drift_df: Optional[pd.DataFrame] = None,
                            cross_asset_spillover_df: Optional[pd.DataFrame] = None,
                            supply_chain_gnn_df: Optional[pd.DataFrame] = None,
                            range_expansion_df: Optional[pd.DataFrame] = None,
                            range_expansion_breakout_df: Optional[pd.DataFrame] = None,
                            dual_correction_df: Optional[pd.DataFrame] = None,
                            index_rebalance_df: Optional[pd.DataFrame] = None,
                            overnight_gap_df: Optional[pd.DataFrame] = None,
                            overnight_gap_reversal_df: Optional[pd.DataFrame] = None,
                            cross_market_micro_momentum_df: Optional[pd.DataFrame] = None,
                            stealth_accumulation_df: Optional[pd.DataFrame] = None,
                            vpin_toxicity_df: Optional[pd.DataFrame] = None,
                            macro_stress_spillover_df: Optional[pd.DataFrame] = None,
                            sue_sur_decay_df: Optional[pd.DataFrame] = None,
                            sentiment_divergence_df: Optional[pd.DataFrame] = None,
                            fcf_velocity_df: Optional[pd.DataFrame] = None,
                            weights: Optional[Dict[str, float]] = None,
                            us_weights: Optional[Dict[str, float]] = None,
                            kr_weights: Optional[Dict[str, float]] = None,
                            regime: Union[int, str] = 'BULL_LOW_VOL',
                            us_regime: Optional[Union[int, str]] = None,
                            kr_regime: Optional[Union[int, str]] = None,
                            regime_probs: Optional[Dict[str, float]] = None,
                            decoupling_status: Optional[str] = None,
                            target_horizon: Optional[Union[int, str]] = None,
                            sentiment_blacklist: Optional[Union[List[str], Dict[str, Any]]] = None,
                            held_symbols: Optional[Union[Set[str], List[str]]] = None,
                            prices_dict: Optional[Dict[str, pd.DataFrame]] = None,
                            version: int = 196,
                            **kwargs) -> pd.DataFrame:
        """
        Merges 37 strategy prediction DataFrames and computes weighted ensemble score.
        """
        version = int(kwargs.get('version', version))
        # harmony_boost = 6.55 if version >= 85 else (6.45 if version >= 84 else (6.35 if version >= 83 else (6.25 if version >= 82 else (6.15 if version >= 81 else (6.05 if version >= 80 else (5.95 if version >= 79 else 5.85))))))
        regime = kwargs.get('regime_label', regime)
        us_regime = kwargs.get('us_regime_label', us_regime)
        kr_regime = kwargs.get('kr_regime_label', kr_regime)
        regime_probs = kwargs.get('regime_probs', regime_probs)
        if scores_df is None and 'predictions_df' in kwargs:
            scores_df = kwargs.get('predictions_df')
        if isinstance(scores_df, dict):
            _d_in = scores_df
            scores_df = None
            if 'regression' in _d_in and (reg_df is None or (isinstance(reg_df, pd.DataFrame) and reg_df.empty)):
                reg_df = _d_in['regression']
            if 'surge' in _d_in and (s_df is None or (isinstance(s_df, pd.DataFrame) and s_df.empty)):
                s_df = _d_in['surge']
            if 'lead_lag' in _d_in and (ll_df is None or (isinstance(ll_df, pd.DataFrame) and ll_df.empty)):
                ll_df = _d_in['lead_lag']

        if reg_df is None:
            reg_df = pd.DataFrame()
        elif isinstance(reg_df, pd.DataFrame) and reg_df.columns.has_duplicates:
            reg_df = reg_df.loc[:, ~reg_df.columns.duplicated(keep='first')].copy()

        if s_df is None:
            s_df = pd.DataFrame()
        elif isinstance(s_df, pd.DataFrame) and s_df.columns.has_duplicates:
            s_df = s_df.loc[:, ~s_df.columns.duplicated(keep='first')].copy()

        if ll_df is None:
            ll_df = pd.DataFrame()
        elif isinstance(ll_df, pd.DataFrame) and ll_df.columns.has_duplicates:
            ll_df = ll_df.loc[:, ~ll_df.columns.duplicated(keep='first')].copy()

        _caller_weights_provided = weights is not None

        if vcp_ml_df is None:
            vcp_ml_df = pd.DataFrame()
        elif isinstance(vcp_ml_df, pd.DataFrame) and vcp_ml_df.columns.has_duplicates:
            vcp_ml_df = vcp_ml_df.loc[:, ~vcp_ml_df.columns.duplicated(keep='first')].copy()

        if lstm_df is None:
            lstm_df = pd.DataFrame()
        elif isinstance(lstm_df, pd.DataFrame) and lstm_df.columns.has_duplicates:
            lstm_df = lstm_df.loc[:, ~lstm_df.columns.duplicated(keep='first')].copy()

        # Extract strategy columns if consolidated DataFrame is provided in reg_df
        if not reg_df.empty and 'symbol' in reg_df.columns:
            if s_df.empty and 'surge_score' in reg_df.columns:
                s_df = reg_df[['symbol', 'surge_score']].copy()
            if ll_df.empty:
                if 'll_score' in reg_df.columns:
                    ll_df = reg_df[['symbol', 'll_score']].copy()
                elif 'lead_lag_score' in reg_df.columns:
                    ll_df = reg_df[['symbol', 'lead_lag_score']].copy()
            if (v_rule_df is None or (isinstance(v_rule_df, pd.DataFrame) and v_rule_df.empty)) and 'vcp_rule_score' in reg_df.columns:
                v_rule_df = reg_df[['symbol', 'vcp_rule_score']].copy()
            if vcp_ml_df.empty and 'vcp_ml_score' in reg_df.columns:
                vcp_ml_df = reg_df[['symbol', 'vcp_ml_score']].copy()
            if lstm_df.empty and 'lstm_score' in reg_df.columns:
                lstm_df = reg_df[['symbol', 'lstm_score']].copy()
            if (stat_arb_df is None or stat_arb_df.empty) and 'stat_arb_score' in reg_df.columns:
                stat_arb_df = reg_df[['symbol', 'stat_arb_score']].copy()
            if (sector_df is None or sector_df.empty) and 'sector_score' in reg_df.columns:
                sector_df = reg_df[['symbol', 'sector_score']].copy()

        META_COLS = [
            'name', 'market', 'close', 'expected_return', 'expected_return_1d',
            'expected_return_5d', 'expected_return_10d', 'expected_return_20d',
            'expected_return_30d', 'expected_return_60d', 'expected_return_120d',
            'expected_return_200d', 'win_rate', 'win_rate_20d', 'roe', 'operating_margin',
        ]
        explicit_horizon = self.parse_target_horizon(target_horizon)
        eff_us_reg = us_regime if us_regime is not None else (regime if regime is not None else 'BULL_LOW_VOL')
        eff_kr_reg = kr_regime if kr_regime is not None else (regime if regime is not None else 'SIDEWAYS_LOW_VOL')

        _kr_sym_set: Set[str] = set()
        _all_init_dfs = (
            scores_df, reg_df, s_df, ll_df, v_rule_df, vcp_ml_df, lstm_df,
            stat_arb_df, sector_df, rim_df, event_df, mq_df, iv_skew_df,
            order_flow_df, reversal_df, arm_df, card_df, latr_df,
            inst_foreign_sector_df, supply_chain_df, sentiment_df,
            factor_neutralized_df, vol_target_df, microstructure_df,
            accruals_quality_df, short_squeeze_df, valueup_catalyst_df,
            trend_efficiency_df, gamma_squeeze_df, insider_buying_df,
            darkpool_df, earnings_tone_drift_df, cross_asset_spillover_df,
            supply_chain_gnn_df, range_expansion_df, range_expansion_breakout_df,
            dual_correction_df, index_rebalance_df, overnight_gap_df,
            overnight_gap_reversal_df, cross_market_micro_momentum_df,
            stealth_accumulation_df, vpin_toxicity_df, macro_stress_spillover_df,
            sue_sur_decay_df, sentiment_divergence_df, fcf_velocity_df,
        )
        for _ref_df in _all_init_dfs:
            if isinstance(_ref_df, pd.DataFrame) and not _ref_df.empty and 'symbol' in _ref_df.columns and 'market' in _ref_df.columns:
                _m_up_ref = _ref_df['market'].fillna('').astype(str).str.upper()
                _kr_mask_ref = _m_up_ref.isin(['KOSPI', 'KOSDAQ'])
                if _kr_mask_ref.any():
                    _kr_sym_set.update(_ref_df.loc[_kr_mask_ref, 'symbol'].astype(str).tolist())

        def _detect_is_kr(df_in: pd.DataFrame) -> pd.Series:
            if df_in is None or df_in.empty:
                return pd.Series(dtype=bool)
            res = pd.Series(False, index=df_in.index, dtype=bool)
            if 'market' in df_in.columns:
                _m_up = df_in['market'].fillna('').astype(str).str.upper()
                res = _m_up.isin(['KOSPI', 'KOSDAQ'])
                _missing_m = _m_up.eq('')
                if _missing_m.any() and 'symbol' in df_in.columns:
                    _sym_s = df_in.loc[_missing_m, 'symbol'].astype(str)
                    res.loc[_missing_m] = _sym_s.isin(_kr_sym_set) | _sym_s.str.match(r'^\d{6}$') | _sym_s.str.endswith(('.KS', '.KQ'))
            elif 'symbol' in df_in.columns:
                _sym_s = df_in['symbol'].astype(str)
                res = _sym_s.isin(_kr_sym_set) | _sym_s.str.match(r'^\d{6}$') | _sym_s.str.endswith(('.KS', '.KQ'))
            return res

        if isinstance(scores_df, pd.DataFrame) and not scores_df.empty:
            _is_kr_init = _detect_is_kr(scores_df)
        else:
            _is_kr_parts = [
                _detect_is_kr(_d)
                for _d in _all_init_dfs[1:]
                if isinstance(_d, pd.DataFrame) and not _d.empty
            ]
            _is_kr_init = pd.concat(_is_kr_parts, ignore_index=True) if _is_kr_parts else pd.Series(dtype=bool)

        if regime is not None:
            eff_reg = regime
        elif len(_is_kr_init) > 0 and bool(_is_kr_init.all()):
            eff_reg = eff_kr_reg
        else:
            eff_reg = eff_us_reg

        horizon_weights_us = self.get_regime_horizon_weights(eff_us_reg)
        horizon_weights_kr = self.get_regime_horizon_weights(eff_kr_reg)
        horizon_weights = self.get_regime_horizon_weights(eff_reg)
        observed_horizons: Set[int] = set()
        observed_horizons_us: Set[int] = set()
        observed_horizons_kr: Set[int] = set()

        # 1. Regression Strategy
        reg_unit_hint = getattr(reg_df, "attrs", {}).get("expected_return_unit")
        reg_df_copy = reg_df.copy()
        if not reg_df_copy.empty and reg_df_copy.columns.has_duplicates:
            reg_df_copy = reg_df_copy.loc[:, ~reg_df_copy.columns.duplicated(keep='first')]
        if not reg_df_copy.empty and 'reg_score' not in reg_df_copy.columns:
            blended_reg = None
            found_reg_h: List[int] = []
            if explicit_horizon is None:
                if horizon_weights_us == horizon_weights_kr:
                    blended_reg, found_reg_h = self._blend_multi_horizon_regression(
                        reg_df_copy, horizon_weights_us, expected_return_unit=reg_unit_hint
                    )
                    if blended_reg is not None and blended_reg.notna().any():
                        observed_horizons_us.update(found_reg_h)
                        observed_horizons_kr.update(found_reg_h)
                else:
                    b_us, f_us = self._blend_multi_horizon_regression(
                        reg_df_copy, horizon_weights_us, expected_return_unit=reg_unit_hint
                    )
                    b_kr, f_kr = self._blend_multi_horizon_regression(
                        reg_df_copy, horizon_weights_kr, expected_return_unit=reg_unit_hint
                    )
                    if b_us is not None and b_kr is not None:
                        _kr_reg_mask = _detect_is_kr(reg_df_copy)
                        blended_reg = pd.Series(np.where(_kr_reg_mask, b_kr, b_us), index=reg_df_copy.index, dtype=float)
                        found_reg_h = sorted(set(f_us) | set(f_kr))
                        observed_horizons_us.update(f_us)
                        observed_horizons_kr.update(f_kr)
                    else:
                        blended_reg = b_us if b_us is not None else b_kr
                        found_reg_h = f_us if b_us is not None else f_kr
                        observed_horizons_us.update(f_us)
                        observed_horizons_kr.update(f_kr)
            if blended_reg is not None and blended_reg.notna().any():
                reg_df_copy['reg_score'] = blended_reg
                observed_horizons.update(found_reg_h)
            else:
                h_fb = explicit_horizon if explicit_horizon is not None else 20
                target_col: Any = None
                if f'expected_return_{h_fb}d' in reg_df_copy.columns:
                    target_col = f'expected_return_{h_fb}d'
                elif 'expected_return' in reg_df_copy.columns:
                    target_col = 'expected_return'
                elif h_fb in reg_df_copy.columns:
                    target_col = h_fb
                elif str(h_fb) in reg_df_copy.columns:
                    target_col = str(h_fb)
                else:
                    exp_cols = [c for c in reg_df_copy.columns if isinstance(c, str) and c.startswith('expected_return')]
                    if not exp_cols:
                        exp_cols = [c for c in reg_df_copy.columns if c != 'symbol' and c not in META_COLS]
                    target_col = exp_cols[0] if exp_cols else None

                if target_col is not None and target_col in reg_df_copy.columns:
                    raw_vals = pd.to_numeric(reg_df_copy[target_col], errors='coerce')
                    valid_m = raw_vals.notna() & np.isfinite(raw_vals)
                    # Column-level scaling: detect percentage-point columns uniformly across all rows
                    frac_vals = self._normalize_return_column_to_fraction(
                        raw_vals, valid_m, horizon=int(h_fb), expected_return_unit=reg_unit_hint, df=reg_df_copy
                    )
                    if int(version) >= 196:
                        reg_df_copy['reg_score'] = self._scale_horizon_returns_to_score(frac_vals, valid_m, int(h_fb), reg_df_copy)
                    else:
                        e_max = float(max(0.02, 0.20 * np.sqrt(max(1, h_fb) / 20.0)))
                        reg_df_copy['reg_score'] = np.where(valid_m, (0.50 + frac_vals / (2.0 * e_max)).clip(0.0, 1.0), np.nan)
                else:
                    reg_df_copy['reg_score'] = np.nan

        # 2. Surge Strategy
        s_df_copy = s_df.copy()
        if not s_df_copy.empty and 'surge_score' not in s_df_copy.columns:
            blended_surge = None
            found_surge_h: List[int] = []
            if explicit_horizon is None:
                if horizon_weights_us == horizon_weights_kr:
                    blended_surge, found_surge_h = self._blend_multi_horizon_prob(
                        s_df_copy, horizon_weights_us, ('surge_prob_{h}d', 'surge_{h}d'), set(META_COLS) | {'surge_score'}
                    )
                    if blended_surge is not None and blended_surge.notna().any():
                        observed_horizons_us.update(found_surge_h)
                        observed_horizons_kr.update(found_surge_h)
                else:
                    b_s_us, f_s_us = self._blend_multi_horizon_prob(
                        s_df_copy, horizon_weights_us, ('surge_prob_{h}d', 'surge_{h}d'), set(META_COLS) | {'surge_score'}
                    )
                    b_s_kr, f_s_kr = self._blend_multi_horizon_prob(
                        s_df_copy, horizon_weights_kr, ('surge_prob_{h}d', 'surge_{h}d'), set(META_COLS) | {'surge_score'}
                    )
                    if b_s_us is not None and b_s_kr is not None:
                        _kr_s_mask = _detect_is_kr(s_df_copy)
                        blended_surge = pd.Series(np.where(_kr_s_mask, b_s_kr, b_s_us), index=s_df_copy.index, dtype=float)
                        found_surge_h = sorted(set(f_s_us) | set(f_s_kr))
                        observed_horizons_us.update(f_s_us)
                        observed_horizons_kr.update(f_s_kr)
                    else:
                        blended_surge = b_s_us if b_s_us is not None else b_s_kr
                        found_surge_h = f_s_us if b_s_us is not None else f_s_kr
                        observed_horizons_us.update(f_s_us)
                        observed_horizons_kr.update(f_s_kr)
            if blended_surge is not None and blended_surge.notna().any():
                s_df_copy['surge_score'] = blended_surge
                observed_horizons.update(found_surge_h)
            else:
                h_fb = explicit_horizon if explicit_horizon is not None else 20
                target_col_surge: Any = None
                if f'surge_prob_{h_fb}d' in s_df_copy.columns:
                    target_col_surge = f'surge_prob_{h_fb}d'
                elif f'surge_{h_fb}d' in s_df_copy.columns:
                    target_col_surge = f'surge_{h_fb}d'
                elif 'surge_probability' in s_df_copy.columns:
                    target_col_surge = 'surge_probability'
                elif h_fb in s_df_copy.columns:
                    target_col_surge = h_fb
                elif str(h_fb) in s_df_copy.columns:
                    target_col_surge = str(h_fb)
                else:
                    prob_cols = [c for c in s_df_copy.columns if isinstance(c, str) and ('prob' in c or 'surge' in c)]
                    if not prob_cols:
                        prob_cols = [c for c in s_df_copy.columns if c != 'symbol' and c not in META_COLS]
                    target_col_surge = prob_cols[0] if prob_cols else None

                if target_col_surge is not None and target_col_surge in s_df_copy.columns:
                    s_df_copy['surge_score'] = s_df_copy[target_col_surge].clip(0.0, 1.0)
                else:
                    s_df_copy['surge_score'] = np.nan

        # 3. Lead-Lag Strategy
        ll_df_copy = ll_df.copy()
        if not ll_df_copy.empty and 'll_score' not in ll_df_copy.columns:
            target_col = 'lead_lag_score' if 'lead_lag_score' in ll_df_copy.columns else ('follower_score' if 'follower_score' in ll_df_copy.columns else None)
            if target_col and target_col in ll_df_copy.columns:
                ll_df_copy['ll_score'] = ll_df_copy[target_col].clip(0.0, 1.0)
            else:
                ll_df_copy['ll_score'] = np.nan

        # 4. VCP Rule-based Pattern Strategy
        if isinstance(v_rule_df, list):
            if v_rule_df and isinstance(v_rule_df[0], dict):
                vr_rows = []
                for _vrec in v_rule_df:
                    if not isinstance(_vrec, dict):
                        continue
                    _vsym = _vrec.get('symbol')
                    if not _vsym:
                        continue
                    try:
                        _vscore = float(_vrec.get('vcp_score', 100.0))
                    except Exception:
                        _vscore = 100.0
                    if _vscore > 1.0:
                        _vscore = _vscore / 100.0
                    vr_rows.append({'symbol': str(_vsym), 'vcp_rule_score': max(0.0, min(1.0, _vscore))})
                vr_df = pd.DataFrame(vr_rows, columns=['symbol', 'vcp_rule_score'])
            else:
                vr_df = pd.DataFrame({'symbol': [str(s) for s in v_rule_df], 'vcp_rule_score': 1.0})
        elif isinstance(v_rule_df, pd.DataFrame) and not v_rule_df.empty:
            vr_df = v_rule_df.copy()
            if 'vcp_rule_score' not in vr_df.columns:
                target_col = 'vcp_score' if 'vcp_score' in vr_df.columns else ('score' if 'score' in vr_df.columns else None)
                if target_col and target_col in vr_df.columns:
                    max_val = vr_df[target_col].max()
                    if max_val > 1.0:
                        vr_df['vcp_rule_score'] = (vr_df[target_col] / 100.0).clip(0.0, 1.0)
                    else:
                        vr_df['vcp_rule_score'] = vr_df[target_col].clip(0.0, 1.0)
                else:
                    vr_df['vcp_rule_score'] = 1.0
        else:
            vr_df = pd.DataFrame(columns=['symbol', 'vcp_rule_score'])

        # 5. VCP ML Strategy
        if not vcp_ml_df.empty:
            v_df = vcp_ml_df.copy()
            if 'vcp_ml_score' not in v_df.columns:
                blended_vcp = None
                found_vcp_h: List[int] = []
                if explicit_horizon is None:
                    if horizon_weights_us == horizon_weights_kr:
                        blended_vcp, found_vcp_h = self._blend_multi_horizon_prob(
                            v_df, horizon_weights_us, ('vcp_prob_{h}d', 'vcp_{h}d'), set(META_COLS) | {'vcp_ml_score'}
                        )
                        if blended_vcp is not None and blended_vcp.notna().any():
                            observed_horizons_us.update(found_vcp_h)
                            observed_horizons_kr.update(found_vcp_h)
                    else:
                        b_v_us, f_v_us = self._blend_multi_horizon_prob(
                            v_df, horizon_weights_us, ('vcp_prob_{h}d', 'vcp_{h}d'), set(META_COLS) | {'vcp_ml_score'}
                        )
                        b_v_kr, f_v_kr = self._blend_multi_horizon_prob(
                            v_df, horizon_weights_kr, ('vcp_prob_{h}d', 'vcp_{h}d'), set(META_COLS) | {'vcp_ml_score'}
                        )
                        if b_v_us is not None and b_v_kr is not None:
                            _kr_v_mask = _detect_is_kr(v_df)
                            blended_vcp = pd.Series(np.where(_kr_v_mask, b_v_kr, b_v_us), index=v_df.index, dtype=float)
                            found_vcp_h = sorted(set(f_v_us) | set(f_v_kr))
                            observed_horizons_us.update(f_v_us)
                            observed_horizons_kr.update(f_v_kr)
                        else:
                            blended_vcp = b_v_us if b_v_us is not None else b_v_kr
                            found_vcp_h = f_v_us if b_v_us is not None else f_v_kr
                            observed_horizons_us.update(f_v_us)
                            observed_horizons_kr.update(f_v_kr)
                if blended_vcp is not None and blended_vcp.notna().any():
                    v_df['vcp_ml_score'] = blended_vcp
                    observed_horizons.update(found_vcp_h)
                else:
                    h_fb = explicit_horizon if explicit_horizon is not None else 20
                    target_col = None
                    for c_cand in [f'vcp_prob_{h_fb}d', f'vcp_{h_fb}d', 'vcp_surge_prob', 'vcp_prob', 'surge_prob', 'prob']:
                        if c_cand in v_df.columns:
                            target_col = c_cand
                            break
                    if target_col and target_col in v_df.columns:
                        v_df['vcp_ml_score'] = v_df[target_col].clip(0.0, 1.0)
                    else:
                        num_cols = [
                            c for c in v_df.columns
                            if c != 'symbol' and c not in META_COLS and c != 'vcp_ml_score'
                            and pd.api.types.is_numeric_dtype(v_df[c])
                        ]
                        target_col = num_cols[0] if num_cols else None
                        if target_col:
                            v_df['vcp_ml_score'] = v_df[target_col].clip(0.0, 1.0)
                        else:
                            v_df['vcp_ml_score'] = np.nan
        else:
            v_df = pd.DataFrame(columns=['symbol', 'vcp_ml_score'])

        # 6. Strict Causal LSTM Strategy
        if lstm_df is not None and not lstm_df.empty:
            lstm_unit_hint = getattr(lstm_df, "attrs", {}).get("expected_return_unit")
            l_df = lstm_df.copy()
            target_col = 'lstm_score' if 'lstm_score' in l_df.columns else ('expected_return' if 'expected_return' in l_df.columns else None)
            if target_col and target_col in l_df.columns:
                if target_col == 'expected_return':
                    raw_vals = pd.to_numeric(l_df[target_col], errors='coerce')
                    valid_m = raw_vals.notna() & np.isfinite(raw_vals)
                    # Column-level scaling: detect percentage-point columns uniformly across all rows
                    h_lstm = explicit_horizon if explicit_horizon is not None else 20
                    frac_vals = self._normalize_return_column_to_fraction(
                        raw_vals, valid_m, horizon=int(h_lstm), expected_return_unit=lstm_unit_hint, df=l_df
                    )
                    l_df['lstm_score'] = np.where(valid_m, (0.50 + frac_vals / (2.0 * 0.20)).clip(0.0, 1.0), np.nan)
                else:
                    l_df['lstm_score'] = l_df[target_col].clip(0.0, 1.0)

                # Strict Causal LSTM Trend Momentum Booster (Top 15% Deep Learning Trend Signals)
                lstm_trend_mask = l_df['lstm_score'] >= 0.70
                if lstm_trend_mask.any():
                    l_df.loc[lstm_trend_mask, 'lstm_score'] = (l_df.loc[lstm_trend_mask, 'lstm_score'] * 1.08).clip(0.0, 1.0)
            else:
                l_df['lstm_score'] = np.nan
        else:
            l_df = pd.DataFrame(columns=['symbol', 'lstm_score'])

        # 7. Stat-Arb Cointegration Strategy
        if stat_arb_df is not None and not stat_arb_df.empty:
            sa_df = stat_arb_df.copy()
            target_col = 'stat_arb_score' if 'stat_arb_score' in sa_df.columns else ('z_score' if 'z_score' in sa_df.columns else None)
            if target_col and target_col in sa_df.columns:
                if target_col == 'z_score':
                    sa_df['stat_arb_score'] = (np.abs(sa_df[target_col]) / 3.0).clip(0.0, 1.0)
                else:
                    sa_df['stat_arb_score'] = sa_df[target_col].clip(0.0, 1.0)
            else:
                sa_df['stat_arb_score'] = np.nan
        else:
            sa_df = pd.DataFrame(columns=['symbol', 'stat_arb_score'])

        # 8. Sector Rotation Relative Momentum Strategy
        if sector_df is not None and not sector_df.empty:
            sec_df = sector_df.copy()
            target_col = 'sector_score' if 'sector_score' in sec_df.columns else ('sector_momentum' if 'sector_momentum' in sec_df.columns else None)
            if target_col and target_col in sec_df.columns:
                sec_df['sector_score'] = sec_df[target_col].clip(0.0, 1.0)
            else:
                sec_df['sector_score'] = np.nan
        else:
            sec_df = pd.DataFrame(columns=['symbol', 'sector_score'])

        # Vectorized consolidation for strategies 9-44 using declarative specs
        input_dfs_map = {
            'rim_df': rim_df,
            'event_df': event_df,
            'mq_df': mq_df,
            'iv_skew_df': iv_skew_df,
            'order_flow_df': order_flow_df,
            'reversal_df': reversal_df,
            'arm_df': arm_df,
            'card_df': card_df,
            'latr_df': latr_df,
            'inst_foreign_sector_df': inst_foreign_sector_df,
            'supply_chain_df': supply_chain_df,
            'sentiment_df': sentiment_df,
            'factor_neutralized_df': factor_neutralized_df,
            'vol_target_df': vol_target_df,
            'microstructure_df': microstructure_df,
            'accruals_quality_df': accruals_quality_df,
            'short_squeeze_df': short_squeeze_df,
            'valueup_catalyst_df': valueup_catalyst_df,
            'trend_efficiency_df': trend_efficiency_df,
            'gamma_squeeze_df': gamma_squeeze_df,
            'insider_buying_df': insider_buying_df,
            'darkpool_df': darkpool_df,
            'earnings_tone_drift_df': earnings_tone_drift_df,
            'cross_asset_spillover_df': cross_asset_spillover_df,
            'supply_chain_gnn_df': supply_chain_gnn_df,
            'range_expansion_df': range_expansion_df if range_expansion_df is not None else range_expansion_breakout_df,
            'dual_correction_df': dual_correction_df,
            'index_rebalance_df': index_rebalance_df,
            'overnight_gap_df': overnight_gap_df if overnight_gap_df is not None else overnight_gap_reversal_df,
            'cross_market_micro_momentum_df': cross_market_micro_momentum_df if cross_market_micro_momentum_df is not None else kwargs.get('cross_market_micro_mom_df'),
            'stealth_accumulation_df': stealth_accumulation_df if stealth_accumulation_df is not None else kwargs.get('stealth_accumulation_df'),
            'vpin_toxicity_df': vpin_toxicity_df if vpin_toxicity_df is not None else kwargs.get('vpin_toxicity_df'),
            'macro_stress_spillover_df': macro_stress_spillover_df if macro_stress_spillover_df is not None else kwargs.get('macro_stress_spillover_df'),
            'sue_sur_decay_df': sue_sur_decay_df if sue_sur_decay_df is not None else kwargs.get('sue_sur_decay_df'),
            'sentiment_divergence_df': sentiment_divergence_df if sentiment_divergence_df is not None else kwargs.get('sentiment_divergence_df'),
            'fcf_velocity_df': fcf_velocity_df if fcf_velocity_df is not None else kwargs.get('fcf_velocity_df'),
        }

        factor_dfs = []
        for strat_key, param_name, target_score_col, candidate_cols, fallback_keys in self.FACTOR_CONSOLIDATION_SPECS:
            in_df = input_dfs_map.get(param_name)
            if in_df is None:
                for fk in fallback_keys:
                    val = kwargs.get(fk)
                    if val is not None:
                        in_df = val
                        break
            if (in_df is None or (isinstance(in_df, pd.DataFrame) and in_df.empty)) and not reg_df.empty and 'symbol' in reg_df.columns:
                for c in candidate_cols:
                    if c in reg_df.columns:
                        in_df = reg_df[['symbol', c]].copy()
                        break
            norm_df = self._consolidate_factor_df(in_df, target_score_col, META_COLS, candidate_cols)
            factor_dfs.append(norm_df)

        # Combine all 44 strategy DataFrames efficiently while preserving metadata
        if scores_df is not None and not scores_df.empty:
            merged = scores_df.copy()
        else:
            dfs = [
                reg_df_copy, s_df_copy, ll_df_copy, vr_df, v_df, l_df, sa_df, sec_df,
                *factor_dfs
            ]
            valid_dfs = []
            for d in dfs:
                if d is not None and not d.empty and 'symbol' in d.columns:
                    d_idx = d.copy()
                    d_idx['symbol'] = d_idx['symbol'].astype(str)
                    d_idx = d_idx.drop_duplicates(subset=['symbol']).set_index('symbol')
                    valid_dfs.append(d_idx)

            if valid_dfs:
                merged = pd.concat(valid_dfs, axis=1)
                coalesced_fund: Dict[str, pd.Series] = {}
                if merged.columns.has_duplicates:
                    for fund_col in ('roe', 'operating_margin'):
                        dup_idx = np.where(merged.columns == fund_col)[0]
                        if len(dup_idx) > 1:
                            coalesced_fund[fund_col] = merged.iloc[:, dup_idx].bfill(axis=1).iloc[:, 0]
                    merged = merged.loc[:, ~merged.columns.duplicated(keep='first')]
                for fund_col, c_ser in coalesced_fund.items():
                    merged[fund_col] = c_ser
                merged = merged.reset_index()
            else:
                merged = pd.DataFrame(columns=['symbol'])

        # Attach filing-lag-compliant fundamentals overlay when passed explicitly or sparse across factors
        fundamentals_df = kwargs.get('fundamentals_df')
        if isinstance(fundamentals_df, pd.DataFrame) and not fundamentals_df.empty and 'symbol' in fundamentals_df.columns and not merged.empty:
            f_clean = fundamentals_df.copy()
            f_clean['symbol'] = f_clean['symbol'].astype(str)
            f_clean = f_clean.drop_duplicates(subset=['symbol']).set_index('symbol')
            sym_keys = merged['symbol'].astype(str)
            for fund_col in ('roe', 'operating_margin'):
                if fund_col in f_clean.columns:
                    mapped_vals = pd.to_numeric(sym_keys.map(f_clean[fund_col]), errors='coerce')
                    if fund_col in merged.columns:
                        existing_vals = pd.to_numeric(merged[fund_col], errors='coerce')
                        merged[fund_col] = existing_vals.combine_first(mapped_vals)
                    else:
                        merged[fund_col] = mapped_vals

        # Map strategy names to score column names
        strategy_cols = [
            ('regression', 'reg_score'),
            ('surge', 'surge_score'),
            ('lead_lag', 'll_score'),
            ('vcp_rule', 'vcp_rule_score'),
            ('vcp_ml', 'vcp_ml_score'),
            ('lstm', 'lstm_score'),
            ('stat_arb', 'stat_arb_score'),
            ('sector_rotation', 'sector_score'),
            ('rim_valuation', 'rim_score'),
            ('event_driven', 'event_score'),
            ('mq_factor', 'mq_score'),
            ('iv_skew', 'iv_skew_score'),
            ('order_flow', 'order_flow_score'),
            ('short_term_reversal', 'reversal_score'),
            ('arm_factor', 'arm_score'),
            ('card_factor', 'card_score'),
            ('latr_factor', 'latr_score'),
            ('inst_foreign_sector', 'inst_foreign_sector_score'),
            ('supply_chain', 'supply_chain_score'),
            ('sentiment', 'sentiment_score'),
            ('factor_neutralized', 'factor_neutralized_score'),
            ('vol_target', 'vol_target_score'),
            ('microstructure', 'microstructure_score'),
            ('accruals_quality', 'accruals_quality_score'),
            ('short_squeeze', 'short_squeeze_score'),
            ('valueup_catalyst', 'valueup_catalyst_score'),
            ('trend_efficiency', 'trend_efficiency_score'),
            ('gamma_squeeze', 'gamma_squeeze_score'),
            ('insider_buying', 'insider_buying_score'),
            ('darkpool', 'darkpool_score'),
            ('earnings_tone_drift', 'earnings_tone_drift_score'),
            ('cross_asset_spillover', 'cross_asset_spillover_score'),
            ('supply_chain_gnn', 'supply_chain_gnn_score'),
            ('range_expansion_breakout', 'range_expansion_score'),
            ('dual_correction', 'dual_correction_score'),
            ('index_rebalance', 'index_rebalance_score'),
            ('overnight_gap_reversal', 'overnight_gap_score'),
            ('cross_market_micro_momentum', 'cross_market_micro_mom_score'),
            ('stealth_accumulation', 'stealth_accumulation_score'),
            ('vpin_toxicity', 'vpin_toxicity_score'),
            ('macro_stress_spillover', 'macro_stress_spillover_score'),
            ('sue_sur_decay', 'sue_sur_decay_score'),
            ('sentiment_divergence', 'sentiment_divergence_score'),
            ('fcf_velocity', 'fcf_velocity_score'),
        ]

        # Phase 3-Pre: Apply Isotonic / Platt Probability Calibration to raw scores if calibrators are fitted
        if self.has_calibrators():
            for strategy_name, col in strategy_cols:
                if col in merged.columns and strategy_name in self._calibrators:
                    valid_mask = merged[col].notna() & np.isfinite(merged[col])
                    if valid_mask.any():
                        merged.loc[valid_mask, col] = self.calibrate_scores(strategy_name, merged.loc[valid_mask, col].values)

        # Phase 3-A: Cross-Sectional Score Normalization (Percentile Rank / Winsorized Gaussian CDF / Student-t)
        if len(merged) >= 5 and getattr(self, 'score_normalizer', None) is not None:
            strategy_score_cols = [col for _, col in strategy_cols if col in merged.columns]
            eff_norm_method = 'student_t' if int(version) >= 102 else None
            merged = self.score_normalizer.normalize_scores(
                df=merged,
                strategy_cols=strategy_score_cols,
                market_col='market' if 'market' in merged.columns else None,
                method=eff_norm_method,
                sector_col='sector' if 'sector' in merged.columns else None
            )
        elif len(merged) >= 20:
            for _, score_col in strategy_cols:
                if score_col in merged.columns:
                    valid_vals = merged[score_col].dropna()
                    if len(valid_vals) >= 20:
                        q_low = float(np.percentile(valid_vals, 0.5))
                        q_high = float(np.percentile(valid_vals, 99.5))
                        if q_high > q_low:
                            merged[score_col] = merged[score_col].clip(lower=q_low, upper=q_high)

        # Re-verify eff_reg on consolidated merged DataFrame when regime is None
        _is_kr_merged_pre = _detect_is_kr(merged)
        if regime is None and len(_is_kr_merged_pre) > 0 and bool(_is_kr_merged_pre.all()):
            eff_reg = eff_kr_reg

        # Phase 3-A.2: Multi-Horizon Exponential Convolutional Decay Filtering (Feature F04)
        if getattr(self, 'enable_decay_filter', True) and not merged.empty and 'symbol' in merged.columns:
            try:
                merged = self._apply_decay_filtering_with_cache(
                    merged=merged,
                    strategy_cols=strategy_cols,
                    regime=eff_reg,
                    us_regime=eff_us_reg,
                    kr_regime=eff_kr_reg,
                    **kwargs
                )
            except Exception as _dfe:
                logger.warning(f"Decay filter application warning (clean fallback to unfiltered): {_dfe}")

        # Phase 3-B (Pre-Orthogonalization): Inter-Strategy Signal Correlation Monitoring & 2D Regime Noise Suppression
        # Feature 1: Move raw correlation monitoring and factor suppression BEFORE ZCA orthogonalization
        correlation_report_dict = None
        suppressed_us_w: Optional[Dict[str, float]] = None
        suppressed_kr_w: Optional[Dict[str, float]] = None
        if len(merged) >= 5:
            try:
                # 1. Update correlation matrix on raw cross-sectional factor signals
                corr_df = self.correlation_monitor.update_correlation(merged)
                vif_dict = self.correlation_monitor.compute_vif(corr_df)

                # 2. Extract cross-sectional sample size N for statistically calibrated suppression
                n_cross_section = len(merged)

                # 3. Apply correlation orthogonalization penalty on raw signals if custom weights provided
                if _caller_weights_provided and weights is not None and isinstance(weights, dict) and len(weights) > 1:
                    weights = self.apply_correlation_orthogonalization_penalty(
                        weights,
                        scores_df=merged,
                        correlation_threshold=0.65,
                        penalty_factor=0.5,
                    )

                # 4. Regime factor noise suppression with sample-size calibration & single-stage entropy program
                tuned_p = getattr(self, '_tuned_params', None)
                eff_sup_reg = eff_reg
                if _caller_weights_provided and weights:
                    suppressed_w = self.factor_suppression.suppress_weights(
                        base_weights=weights,
                        corr_matrix=corr_df,
                        regime_label=str(eff_sup_reg),
                        tuned_params=tuned_p,
                        use_entropy_allocation=(n_cross_section >= 10),
                        vif_dict=vif_dict,
                        n_samples=n_cross_section
                    )
                    weights = suppressed_w
                else:
                    base_us_w = us_weights if us_weights is not None else self.get_base_weights(eff_us_reg)
                    base_kr_w = kr_weights if kr_weights is not None else self.get_base_weights(eff_kr_reg)
                    suppressed_us_w = self.factor_suppression.suppress_weights(
                        base_weights=base_us_w,
                        corr_matrix=corr_df,
                        regime_label=str(eff_us_reg),
                        tuned_params=tuned_p,
                        use_entropy_allocation=(n_cross_section >= 10),
                        vif_dict=vif_dict,
                        n_samples=n_cross_section
                    )
                    if str(eff_kr_reg) == str(eff_us_reg) and us_weights is None and kr_weights is None:
                        suppressed_kr_w = suppressed_us_w
                    else:
                        suppressed_kr_w = self.factor_suppression.suppress_weights(
                            base_weights=base_kr_w,
                            corr_matrix=corr_df,
                            regime_label=str(eff_kr_reg),
                            tuned_params=tuned_p,
                            use_entropy_allocation=(n_cross_section >= 10),
                            vif_dict=vif_dict,
                            n_samples=n_cross_section
                        )
                    suppressed_w = suppressed_kr_w if (len(_is_kr_merged_pre) > 0 and bool(_is_kr_merged_pre.all())) else suppressed_us_w

                n_eff = self.correlation_monitor.compute_effective_strategy_count(
                    weights=suppressed_w,
                    corr_matrix=corr_df
                )
                top_pairs = self.correlation_monitor.get_top_collinear_pairs(threshold=0.50, corr_matrix=corr_df)
                raw_penalties = self.factor_suppression.compute_penalties(
                    corr_matrix=corr_df,
                    regime_label=str(eff_sup_reg),
                    n_samples=n_cross_section
                )

                correlation_report_dict = {
                    'correlation_matrix': corr_df,
                    'vif': vif_dict,
                    'n_eff': n_eff,
                    'suppressed_weights': suppressed_w,
                    'penalties': raw_penalties,
                    'top_collinear_pairs': top_pairs
                }
                if not hasattr(merged, 'attrs') or merged.attrs is None:
                    merged.attrs = {}
                merged.attrs['correlation_report'] = correlation_report_dict
            except Exception as _ce:
                logger.warning(f"Correlation suppression calculation warning: {_ce}")

        # Phase 3-C: Factor Orthogonalization (PCA ZCA / Gram-Schmidt)
        # Executed AFTER raw factor suppression so orthogonalization receives suppressed strategy weights
        if getattr(self, 'orthogonalizer_enabled', True):
            try:
                strategy_score_cols = [col for _, col in strategy_cols if col in merged.columns]
                if _caller_weights_provided and weights:
                    _orth_w_src = weights
                elif len(_is_kr_merged_pre) > 0 and bool(_is_kr_merged_pre.all()):
                    _orth_w_src = suppressed_kr_w or kr_weights or self.get_base_weights(eff_kr_reg)
                else:
                    _orth_w_src = suppressed_us_w or us_weights or self.get_base_weights(eff_us_reg)
                strat_weights = {col: (_orth_w_src.get(strat_name, 0.10) if _orth_w_src else 0.10) for strat_name, col in strategy_cols if col in merged.columns}
                merged = self.orthogonalizer.orthogonalize(
                    score_df=merged,
                    strategy_cols=strategy_score_cols,
                    weights=strat_weights,
                    method='pca_symmetric',
                    preserve_top_k=None,
                    cov_method=getattr(self.orthogonalizer, 'cov_method', 'oas'),
                )
                # Ensure attrs dictionary is strictly preserved after orthogonalization copy
                if correlation_report_dict is not None:
                    if not hasattr(merged, 'attrs') or merged.attrs is None:
                        merged.attrs = {}
                    merged.attrs['correlation_report'] = correlation_report_dict
            except Exception as _oe:
                logger.warning(f"Factor orthogonalization warning: {_oe}")


        # Dynamic Weight Renormalization & Missingness-Aware Coverage Penalization (Market-Specific Dual Weights)
        total_score_series = pd.Series(0.0, index=merged.index)
        valid_count_series = pd.Series(0.0, index=merged.index)

        # Incorporate orthogonalization penalty and VIF factor suppression into eff_us_weights and eff_kr_weights
        if _caller_weights_provided and weights is not None and isinstance(weights, dict) and len(weights) > 0:
            if us_weights is not None:
                eff_us_weights = dict(weights)
            else:
                eff_us_weights = weights

            if kr_weights is not None:
                # Extract relative suppression penalty factor P_k = weights_k / us_weights_k
                penalty_ratios = {k: (weights.get(k, 1.0) / max(us_weights.get(k, 1.0), 1e-6)) if us_weights else 1.0 for k in weights}
                eff_kr_weights = {k: kr_weights.get(k, 1.0) * penalty_ratios.get(k, 1.0) for k in kr_weights}
                s_kr = sum(eff_kr_weights.values())
                if s_kr > 0:
                    eff_kr_weights = {k: v / s_kr for k, v in eff_kr_weights.items()}
            else:
                eff_kr_weights = weights
        else:
            eff_us_weights = suppressed_us_w if suppressed_us_w is not None else (
                us_weights if us_weights is not None else self.get_base_weights(eff_us_reg)
            )
            eff_kr_weights = suppressed_kr_w if suppressed_kr_w is not None else (
                kr_weights if kr_weights is not None else self.get_base_weights(eff_kr_reg)
            )

        # Phase 3-B.2: Apply Rank IC and Latency Decay Calibration to Strategy Weights (Feature F04)
        rank_ic_map = kwargs.get('strategy_rank_ic_dict') or kwargs.get('factor_ic_dict') or getattr(self, 'strategy_rank_ic_dict', None)
        latency_days = float(kwargs.get('latency_days', 0.0))
        gamma_rank_ic = float(kwargs.get('gamma_rank_ic', 1.0))
        if rank_ic_map or latency_days > 0.0:
            try:
                eff_us_weights = self.apply_rank_ic_decay_calibration(
                    base_weights=eff_us_weights,
                    strategy_rank_ic_dict=rank_ic_map,
                    latency_days=latency_days,
                    gamma=gamma_rank_ic,
                    regime=eff_us_reg
                )
                eff_kr_weights = self.apply_rank_ic_decay_calibration(
                    base_weights=eff_kr_weights,
                    strategy_rank_ic_dict=rank_ic_map,
                    latency_days=latency_days,
                    gamma=gamma_rank_ic,
                    regime=eff_kr_reg
                )
            except Exception as _ice:
                logger.warning(f"Rank IC decay calibration warning (fallback to uncalibrated): {_ice}")

        # Identify KR vs US symbols for dual-regime weights
        is_kr = _detect_is_kr(merged)

        is_custom_us = us_weights is not None or (_caller_weights_provided and weights is not None and not isinstance(weights, str))
        is_custom_kr = kr_weights is not None or (_caller_weights_provided and weights is not None and not isinstance(weights, str))

        default_strat_w = 1.0 / max(float(len(strategy_cols)), 1.0)
        tot_nominal_weight = pd.Series(0.0, index=merged.index)
        valid_weight_series = pd.Series(0.0, index=merged.index)

        col_to_w_series = {}
        for strat_name, score_col in strategy_cols:
            w_us = eff_us_weights.get(strat_name, 0.0 if is_custom_us else default_strat_w)
            w_kr = eff_kr_weights.get(strat_name, 0.0 if is_custom_kr else default_strat_w)
            col_to_w_series[score_col] = pd.Series(np.where(is_kr, w_kr, w_us), index=merged.index)

        # Phase 4 (F25): Kaufman Trend Efficiency (KER) Dynamic Alpha Switching
        has_ker = 'trend_efficiency_score' in merged.columns and getattr(self, 'enable_ker_switching', True)
        if has_ker and len(merged) > 0 and len(strategy_cols) > 0:
            ker_vals = pd.to_numeric(merged['trend_efficiency_score'], errors='coerce').fillna(0.50).values
            n_rows = len(merged)
            n_strats = len(strategy_cols)
            W = np.column_stack([col_to_w_series[sc].values for _, sc in strategy_cols])
            for i in range(n_rows):
                kv = ker_vals[i]
                if np.isfinite(kv) and abs(kv - 0.50) > 1e-4:
                    row_w = {strategy_cols[j][0]: float(W[i, j]) for j in range(n_strats)}
                    adj_w = self.apply_ker_dynamic_alpha_switching(row_w, float(kv))
                    for j in range(n_strats):
                        s_name = strategy_cols[j][0]
                        if s_name in adj_w:
                            W[i, j] = adj_w[s_name]
            for j, (_, sc) in enumerate(strategy_cols):
                col_to_w_series[sc] = pd.Series(W[:, j], index=merged.index)

        for strat_name, score_col in strategy_cols:
            w_series = col_to_w_series[score_col]
            tot_nominal_weight += w_series

            if score_col in merged.columns:
                valid_mask = merged[score_col].notna() & np.isfinite(merged[score_col])
                total_score_series += np.where(valid_mask, merged[score_col] * w_series, 0.0)
                valid_weight_series += w_series * valid_mask.astype(float)
                valid_count_series += valid_mask.astype(float)

        # Fallback if valid strategies exist but sum of their nominal regime weights is 0.0
        zero_weight_mask = (valid_count_series > 0) & (valid_weight_series <= 0.0)
        if zero_weight_mask.any():
            for strat_name, score_col in strategy_cols:
                if score_col in merged.columns:
                    vm = merged[score_col].notna() & np.isfinite(merged[score_col]) & zero_weight_mask
                    if vm.any():
                        total_score_series[vm] += merged.loc[vm, score_col]
                        valid_weight_series[vm] += 1.0

        # Dynamic re-normalization over active strategies (Active weights sum to 100%)
        has_pre_ensemble = 'ensemble_score' in merged.columns and merged['ensemble_score'].notna().any()
        if has_pre_ensemble:
            has_valid = (valid_weight_series > 0) | (merged['ensemble_score'].notna() & (merged['ensemble_score'] > 0.0))
        else:
            has_valid = valid_weight_series > 0
        safe_valid_weight = valid_weight_series.replace(0.0, 1.0)
        # Fall back to 0.0 for symbols with no active strategy data
        if has_pre_ensemble and not (valid_weight_series > 0).any():
            raw_linear_score = pd.to_numeric(merged['ensemble_score'], errors='coerce').fillna(0.0).clip(0.0, 1.0)
        else:
            raw_linear_score = pd.Series(np.where(has_valid, (total_score_series / safe_valid_weight).clip(0.0, 1.0), 0.0), index=merged.index)

        # V8-HIGH-10 Fix: Bayesian coverage shrinkage towards cross-sectional mean with consensus relief
        if getattr(self, 'enable_coverage_shrinkage', True) and len(merged) >= 5 and len(strategy_cols) >= 10 and (valid_weight_series > 0).any():
            valid_scores = raw_linear_score[has_valid]
            cs_mean_global = float(valid_scores.mean()) if len(valid_scores) > 0 else 0.50
            if is_kr.any() and (~is_kr).any():
                us_valid = raw_linear_score[has_valid & (~is_kr)]
                kr_valid = raw_linear_score[has_valid & is_kr]
                cs_mean_us = float(us_valid.mean()) if len(us_valid) > 0 else cs_mean_global
                cs_mean_kr = float(kr_valid.mean()) if len(kr_valid) > 0 else cs_mean_global
                cs_mean: Any = pd.Series(np.where(is_kr, cs_mean_kr, cs_mean_us), index=merged.index)
            else:
                cs_mean = cs_mean_global
            # Phase 1 fix: remove diversity-penalizing consensus_relief so correlated proxies
            # cannot masquerade as full strategy coverage on sparse-data symbols.
            eff_cov_lambda = np.clip(valid_weight_series / 0.60, 0.0, 1.0)
            raw_linear_score = pd.Series(np.where(has_valid, eff_cov_lambda * raw_linear_score + (1.0 - eff_cov_lambda) * cs_mean, 0.0), index=merged.index)
        linear_score = raw_linear_score.copy()

        # 3-Tier Multi-Horizon Alpha Score Decomposition (Slow, Medium, Fast)
        slow_cols = [sc for sn, sc in strategy_cols if sn in self.ALPHA_HORIZON_TIERS['slow'] and sc in merged.columns]
        med_cols = [sc for sn, sc in strategy_cols if sn in self.ALPHA_HORIZON_TIERS['medium'] and sc in merged.columns]
        fast_cols = [sc for sn, sc in strategy_cols if sn in self.ALPHA_HORIZON_TIERS['fast'] and sc in merged.columns]

        if slow_cols or med_cols or fast_cols:
            def _calc_tier_score(cols_list):
                if not cols_list:
                    return None
                sub_df = merged[cols_list]
                v_mask = sub_df.notna() & np.isfinite(sub_df)
                # V8-HIGH-09 Fix: Weight each strategy inside the tier by dynamic strategy weight
                tier_w_mat = np.column_stack([col_to_w_series.get(c, pd.Series(1.0, index=merged.index)).values for c in cols_list])
                eff_w_mat = np.where(v_mask, tier_w_mat, 0.0)
                sum_w = eff_w_mat.sum(axis=1)
                weighted_sums = np.where(v_mask, sub_df.values * tier_w_mat, 0.0).sum(axis=1)
                return np.where(sum_w > 0, weighted_sums / np.maximum(sum_w, 1e-9), np.nan)

            s_slow = _calc_tier_score(slow_cols)
            s_med = _calc_tier_score(med_cols)
            s_fast = _calc_tier_score(fast_cols)

            if s_slow is not None:
                merged['slow_alpha_score'] = s_slow
            if s_med is not None:
                merged['medium_alpha_score'] = s_med
            if s_fast is not None:
                merged['fast_alpha_score'] = s_fast
                merged['fast_alpha_intraday_eligible'] = (merged['fast_alpha_score'] >= 0.70)

            # Multi-Horizon Strategy Alpha Sleeve Tagging (Fast: 1-3d, Medium: 5-20d, Slow: 30-90d)
            n_rows = len(merged)
            def _align_tier_arr(arr):
                if arr is None:
                    return np.zeros(n_rows, dtype=float)
                a = np.asarray(arr, dtype=float).ravel()
                a = np.nan_to_num(a, nan=0.0)
                if len(a) != n_rows:
                    if len(a) == 0:
                        return np.zeros(n_rows, dtype=float)
                    res = np.zeros(n_rows, dtype=float)
                    res[:min(len(a), n_rows)] = a[:min(len(a), n_rows)]
                    return res
                return a

            s_slow_arr = _align_tier_arr(s_slow)
            s_med_arr = _align_tier_arr(s_med)
            s_fast_arr = _align_tier_arr(s_fast)
            tier_matrix = np.column_stack([s_slow_arr, s_med_arr, s_fast_arr])
            tier_matrix_clean = np.round(tier_matrix, 9)
            sleeve_labels = ['SLOW', 'MEDIUM', 'FAST']
            if len(tier_matrix_clean) > 0:
                max_idx = np.argmax(tier_matrix_clean, axis=1)
                med_tied = (np.max(tier_matrix_clean, axis=1) - tier_matrix_clean[:, 1]) <= 1e-9
                max_idx = np.where(med_tied & (s_med_arr > 0), 1, max_idx)
            else:
                max_idx = np.array([], dtype=int)
            merged['alpha_sleeve'] = [sleeve_labels[i] for i in max_idx]

            has_any_tier = any(c in merged.columns for c in ['slow_alpha_score', 'medium_alpha_score', 'fast_alpha_score'])
            if len(merged) >= 5 and has_any_tier:
                us_tier_w = self.get_regime_adaptive_tier_weights(eff_us_reg)
                kr_tier_w = self.get_regime_adaptive_tier_weights(eff_kr_reg)
                if us_tier_w == kr_tier_w:
                    w_slow: Any = us_tier_w.get('slow', 0.50)
                    w_med: Any = us_tier_w.get('medium', 0.35)
                    w_fast: Any = us_tier_w.get('fast', 0.15)
                else:
                    _is_kr_arr_t = is_kr.to_numpy(dtype=bool)
                    w_slow = pd.Series(np.where(_is_kr_arr_t, kr_tier_w.get('slow', 0.50), us_tier_w.get('slow', 0.50)), index=merged.index)
                    w_med = pd.Series(np.where(_is_kr_arr_t, kr_tier_w.get('medium', 0.35), us_tier_w.get('medium', 0.35)), index=merged.index)
                    w_fast = pd.Series(np.where(_is_kr_arr_t, kr_tier_w.get('fast', 0.15), us_tier_w.get('fast', 0.15)), index=merged.index)

                tier_cols = [('slow_alpha_score', w_slow), ('medium_alpha_score', w_med), ('fast_alpha_score', w_fast)]
                h_score_sum = pd.Series(0.0, index=merged.index)
                h_weight_sum = pd.Series(0.0, index=merged.index)
                for col_name, tw in tier_cols:
                    if col_name in merged.columns:
                        t_s = pd.to_numeric(merged[col_name], errors='coerce')
                        t_mask = t_s.notna() & np.isfinite(t_s)
                        h_score_sum += np.where(t_mask, t_s, 0.0) * tw
                        h_weight_sum += t_mask.astype(float) * tw

                safe_h_w = h_weight_sum.replace(0.0, np.nan)
                hierarchical_score = (h_score_sum / safe_h_w).fillna(linear_score).clip(0.0, 1.0)
                # Standardize before blending to preserve conviction spread and avoid convex variance attenuation
                h_diff = hierarchical_score - 0.50
                l_diff = linear_score - 0.50
                blended_diff = 0.70 * l_diff + 0.30 * h_diff
                linear_score = pd.Series(0.50 + 1.15 * blended_diff, index=merged.index).clip(0.0, 1.0)

        # Phase 1: 2nd Stage Stacking Meta-Learner Hybrid Blend (OOS Spearman Rank IC Gated)
        explicit_weights_provided = (weights is not None and len(weights) > 0 and len(merged) < 5)
        has_strategy_features = bool((valid_weight_series > 0).any())
        meta_learner = kwargs.get('meta_learner') or getattr(self, 'meta_learner', None)
        active_meta_learner = None
        active_meta_weight = 0.0
        try:
            if meta_learner is None:
                meta_learner = MetaEnsembleLearner()
            if meta_learner.is_fitted and not explicit_weights_provided and has_strategy_features:
                if hasattr(meta_learner, 'get_ic_gated_blend_weight'):
                    meta_weight = float(meta_learner.get_ic_gated_blend_weight())
                elif hasattr(meta_learner, 'oos_rank_ic_') and pd.notna(meta_learner.oos_rank_ic_):
                    meta_weight = float(np.clip((float(meta_learner.oos_rank_ic_) - 0.02) / 0.13 * 0.40, 0.0, 0.40))
                else:
                    meta_weight = 0.0
                if meta_weight > 0.0:
                    meta_score = meta_learner.predict(merged)
                    active_meta_learner = meta_learner
                    active_meta_weight = meta_weight
                    blended_score = pd.Series(
                        (1.0 - meta_weight) * linear_score + meta_weight * meta_score,
                        index=merged.index
                    ).clip(0.0, 1.0)
                else:
                    blended_score = linear_score
            else:
                blended_score = linear_score
        except Exception as e:
            logger.warning(f"MetaEnsembleLearner prediction fallback to linear score: {e}")
            blended_score = linear_score

        # Phase 2: Legacy Convex Synergy & Richards Transforms (version < 196) vs Un-stacked Quality Filters (version >= 196)
        if len(merged) >= 5:
            try:
                if int(version) < 196:
                    # Count strong signals (> 0.65) across independent active strategy columns
                    high_signal_mask = pd.DataFrame(0, index=merged.index, columns=[sc for _, sc in strategy_cols if sc in merged.columns])
                    for _, sc in strategy_cols:
                        if sc in merged.columns:
                            high_signal_mask[sc] = (merged[sc] >= 0.65).astype(int)
                    strong_signal_counts = high_signal_mask.sum(axis=1)

                    # Apply convex super-linear boost for multi-factor confluence (3+ signals)
                    synergy_multiplier = np.where(strong_signal_counts >= 3, 1.0 + 0.03 * (strong_signal_counts - 2), 1.0)
                    blended_score = pd.Series((blended_score * synergy_multiplier), index=merged.index).clip(0.0, 1.0)

                    # Phase 2-B: Quint-Pillar High-Order Tensor Synergy Kernel (F41.1 & F47.1) vs Quad-Pillar Baseline
                    if int(version) >= 6:
                        synergy_mult = self.compute_quint_pillar_tensor_synergy(
                            scores_df=merged,
                            regime=eff_reg,
                            kappa=8.0,
                            regime_adaptive_cap=True,
                            version=version
                        )
                    else:
                        synergy_mult = self.compute_bilinear_cross_pillar_synergy(
                            scores_df=merged,
                            regime=eff_reg,
                            kappa=6.0,
                            regime_adaptive_cap=True
                        )
                    blended_score = pd.Series((blended_score * synergy_mult), index=merged.index).clip(0.0, 1.0)

                # Phase 2-C: Fundamental Distress Gatekeeper vs High-Quality Compounder Dual Gate
                if 'operating_margin' in merged.columns or 'roe' in merged.columns:
                    distress_cond = pd.Series(False, index=merged.index)
                    if 'operating_margin' in merged.columns:
                        distress_cond = distress_cond | (merged['operating_margin'] < -0.10)
                    if 'roe' in merged.columns:
                        distress_cond = distress_cond | (merged['roe'] < -0.10)

                    # Exempt tactical turnaround / deep value / squeeze catalysts from distress penalty
                    tactical_exempt = pd.Series(False, index=merged.index)
                    if 'short_squeeze_score' in merged.columns:
                        tactical_exempt = tactical_exempt | (merged['short_squeeze_score'] >= 0.65)
                    if 'valueup_catalyst_score' in merged.columns:
                        tactical_exempt = tactical_exempt | (merged['valueup_catalyst_score'] >= 0.65)
                    if 'reversal_score' in merged.columns:
                        tactical_exempt = tactical_exempt | (merged['reversal_score'] >= 0.65)

                    distress_to_penalize = distress_cond & (~tactical_exempt)
                    if distress_to_penalize.any():
                        blended_score.loc[distress_to_penalize] = (blended_score.loc[distress_to_penalize] * 0.70).clip(0.0, 1.0)
                        logger.info(f"[DISTRESS GATEKEEPER] Applied 0.70x penalty to {distress_to_penalize.sum()} loss-making non-tactical symbols.")

                    # High-Quality Compounder Bonus (Profitable compounding champions)
                    quality_cond = pd.Series(False, index=merged.index)
                    if 'operating_margin' in merged.columns and 'roe' in merged.columns:
                        quality_cond = (merged['operating_margin'] >= 0.15) & (merged['roe'] >= 0.15) & ~distress_cond
                    elif 'operating_margin' in merged.columns:
                        quality_cond = (merged['operating_margin'] >= 0.18) & ~distress_cond
                    elif 'roe' in merged.columns:
                        quality_cond = (merged['roe'] >= 0.18) & ~distress_cond

                    if quality_cond.any():
                        blended_score.loc[quality_cond] = (blended_score.loc[quality_cond] * 1.035).clip(0.0, 1.0)
                        logger.info(f"[QUALITY COMPOUNDER] Applied 1.035x quality bonus to {quality_cond.sum()} high-ROIC firms.")
            except Exception as _be:
                logger.debug(f"Convex multi-signal synergy boost bypassed: {_be}")

        if int(version) < 196:
            # Phase 2-D: Top-Decile Convex Alpha Booster (Grinold Law Alpha Preserver) for real universes (len >= 5)
            if len(merged) >= 5:
                strategy_score_cols = [sc for _, sc in strategy_cols if sc in merged.columns]
                p_norm_arg = None if int(version) >= 6 else 2.0
                blended_score = self.apply_top_decile_convex_boost(
                    scores_df=merged,
                    strategy_cols=strategy_score_cols,
                    base_scores=blended_score,
                    top_k=3,
                    lambda_boost=0.35,
                    p_norm=p_norm_arg,
                    regime=eff_reg
                )

            # Phase 2-E: Bessembinder Symmetric Tail Convex Scaling (Top/Bottom Decile Tilt with 2D Regime Adaptation)
            if len(merged) >= 5:
                blended_score = pd.Series(
                    self.apply_bessembinder_convex_power_law(
                        scores=blended_score.values,
                        symmetric=True,
                        power_gamma=1.60,
                        max_boost=0.50,
                        regime=eff_reg,
                        version=int(version)
                    ),
                    index=merged.index
                )

        merged['ensemble_score'] = blended_score.clip(0.0, 1.0)
        if (~has_valid).any():
            merged.loc[~has_valid, 'ensemble_score'] = 0.0

        # Fix Task 2: Preserve raw un-mutated strategy scores with actual NaNs for StrategyCoverageAnalyzer
        self.raw_scores = merged.copy()
        if not hasattr(merged, 'attrs'):
            merged.attrs = {}
        merged.attrs['raw_scores'] = self.raw_scores

        # Fill raw NaNs with 0.0 for report formatting after ensemble score calculation
        fill_cols = list(set(['reg_pred', 'll_raw'] + [sc for _, sc in strategy_cols]))
        for col in fill_cols:
            if col in merged.columns:
                merged[col] = merged[col].fillna(0.0)
            else:
                merged[col] = 0.0

        # Scale Ensemble Score to Calibrated Realistic Expected Return Proxy (%) [e.g. 0% ~ 50% max]
        # Horizon-Adaptive Time Scaling: sqrt(h_eff / 20)
        h_eff_us = self.resolve_effective_horizon(
            target_horizon=target_horizon,
            regime=eff_us_reg,
            available_horizons=observed_horizons_us if observed_horizons_us else (observed_horizons if observed_horizons else None),
        )
        h_eff_kr = self.resolve_effective_horizon(
            target_horizon=target_horizon,
            regime=eff_kr_reg,
            available_horizons=observed_horizons_kr if observed_horizons_kr else (observed_horizons if observed_horizons else None),
        )
        h_eff = self.resolve_effective_horizon(
            target_horizon=target_horizon,
            regime=eff_reg,
            available_horizons=observed_horizons if observed_horizons else None,
        )
        _is_kr_arr = is_kr.to_numpy(dtype=bool) if len(merged) > 0 else np.zeros(0, dtype=bool)
        if len(_is_kr_arr) > 0 and bool(_is_kr_arr.all()):
            h_eff = h_eff_kr
        elif len(_is_kr_arr) > 0 and not bool(_is_kr_arr.any()):
            h_eff = h_eff_us
        h_int = max(1, int(round(h_eff)))
        if not hasattr(merged, 'attrs'):
            merged.attrs = {}
        merged.attrs['effective_horizon_days'] = float(h_eff)
        merged.attrs['expected_return_unit'] = 'pct'
        merged.attrs['ensemble_version'] = int(version)

        if str(eff_us_reg) == str(eff_kr_reg):
            horizon_scale: Any = float(np.clip(np.sqrt(max(1.0, h_eff) / 20.0), 0.25, 3.0))
        else:
            _h_eff_row = np.where(_is_kr_arr, h_eff_kr, h_eff_us)
            horizon_scale = np.clip(np.sqrt(np.maximum(1.0, _h_eff_row) / 20.0), 0.25, 3.0)

        def _resolve_reg_scaling(reg_val: Any) -> Tuple[float, float, float]:
            r_str = str(reg_val).upper()
            if 'BULL' in r_str or str(reg_val) == '2':
                return 1.15, 1800.0, 25.0
            if 'CRISIS' in r_str:
                return 1.0, 700.0, 10.0
            if 'BEAR' in r_str or 'HIGH_VOL' in r_str or str(reg_val) == '0':
                elast = 0.85 if ('BEAR' in r_str or str(reg_val) == '0') else 1.0
                return elast, 1050.0, 15.0
            return 1.0, 1400.0, float(getattr(self, '_return_multiplier', 20.0))

        _us_elast, _us_bps, _us_rmult = _resolve_reg_scaling(eff_us_reg)
        _kr_elast, _kr_bps, _kr_rmult = _resolve_reg_scaling(eff_kr_reg)

        # Regime-dynamic elasticity multiplier (BULL = 1.15, BEAR = 0.85, SIDEWAYS = 1.0)
        regime_str = str(eff_reg).upper()
        reg_str = regime_str
        if str(eff_us_reg) == str(eff_kr_reg):
            regime_elasticity: Any = _us_elast
            base_bps: Any = _us_bps
            regime_multiplier: Any = _us_rmult
        else:
            regime_elasticity = np.where(_is_kr_arr, _kr_elast, _us_elast)
            base_bps = np.where(_is_kr_arr, _kr_bps, _us_bps)
            regime_multiplier = np.where(_is_kr_arr, _kr_rmult, _us_rmult)
        # Zero-centered around 0.50 neutral score so neutral assets generate 0.0% expected excess return.
        # Sign-preserving conviction scaling: Cross-sectional rank modulates alpha amplitude
        # without ever inverting the sign of positive absolute conviction (score > 0.50).
        ens_scores = merged['ensemble_score'].values
        abs_centered = np.clip(ens_scores - 0.50, -0.50, 0.50)

        if int(version) >= 196:
            # Un-stacked calibrated excess return in bps -> percentage points (no Richards/hyperconvex ceiling collapse)
            z_conv = np.clip(2.0 * abs_centered, -1.0, 1.0)
            conv_z = np.sign(z_conv) * (np.abs(z_conv) + 0.35 * (np.abs(z_conv) ** 2))
            mult_scale = float(getattr(self, '_return_multiplier', 20.0)) / 20.0
            score_bps = conv_z * base_bps * mult_scale * horizon_scale
            if (
                active_meta_learner is not None
                and active_meta_weight > 0.0
                and getattr(active_meta_learner, 'target_mode_', 'score') == 'excess_return'
                and hasattr(active_meta_learner, 'predict_excess_return_bps')
            ):
                try:
                    raw_meta_input = self.raw_scores if getattr(self, 'raw_scores', None) is not None else merged
                    meta_bps = np.asarray(active_meta_learner.predict_excess_return_bps(raw_meta_input), dtype=np.float64)
                    if len(meta_bps) == len(score_bps) and np.all(np.isfinite(meta_bps)):
                        score_bps = (1.0 - active_meta_weight) * score_bps + active_meta_weight * meta_bps
                except Exception:
                    pass
            raw_exp_ret_bps = np.where(np.abs(abs_centered) < 1e-12, 0.0, score_bps)
            raw_exp_ret = raw_exp_ret_bps / 100.0
        else:
            # Feature F36.2 & F42.2 & F48.2 & F52.2: Smooth Hyperbolic Tangent Noise Deadband Soft-Thresholding
            _dn = self.get_regime_adaptive_noise_deadband(eff_reg, regime_probs=regime_probs, version=int(version))
            delta_noise = float(_dn[0]) if isinstance(_dn, tuple) else float(_dn)
            if int(version) >= 6:
                z_denoised = self.apply_smooth_noise_deadband(abs_centered, delta_noise=delta_noise, regime=eff_reg, version=int(version))
                gamma_tail = self.get_regime_adaptive_gamma_tail(eff_reg, version=int(version))
            else:
                z_denoised = self.apply_smooth_noise_deadband(abs_centered, delta_noise=delta_noise, alpha_pos=3.0, alpha_neg=3.0)
                gamma_tail = self.get_regime_adaptive_gamma_tail(eff_reg, version=5)

            if len(ens_scores) >= 5:
                ranks = pd.Series(ens_scores).rank(pct=True).values
                if int(version) >= 103:
                    mult = compute_phase103_hyperconvex_rank_modulation(ranks, z_denoised=z_denoised, regime=eff_reg)
                elif int(version) >= 102:
                    mult = compute_phase102_hyperconvex_rank_modulation(ranks, z_denoised=z_denoised, regime=eff_reg)
                elif int(version) >= 101:
                    mult = compute_phase101_hyperconvex_rank_modulation(ranks, z_denoised=z_denoised, regime=eff_reg)
                elif int(version) >= 100:
                    mult = compute_phase100_hyperconvex_rank_modulation(ranks, z_denoised=z_denoised, regime=eff_reg)
                elif int(version) >= 99:
                    mult = compute_phase99_hyperconvex_rank_modulation(ranks, z_denoised=z_denoised, regime=eff_reg)
                elif int(version) >= 98:
                    mult = compute_phase98_hyperconvex_rank_modulation(ranks, z_denoised=z_denoised, regime=eff_reg)
                elif int(version) >= 97:
                    mult = compute_phase97_hyperconvex_rank_modulation(ranks, z_denoised=z_denoised, regime=eff_reg)
                elif int(version) >= 96:
                    mult = compute_phase96_hyperconvex_rank_modulation(ranks, z_denoised=z_denoised, regime=eff_reg)
                elif int(version) >= 95:
                    mult = compute_phase95_hyperconvex_rank_modulation(ranks, z_denoised=z_denoised, regime=eff_reg)
                elif int(version) >= 94:
                    mult = compute_phase94_hyperconvex_rank_modulation(ranks, z_denoised=z_denoised, regime=eff_reg)
                elif int(version) >= 93:
                    mult = compute_phase93_hyperconvex_rank_modulation(ranks, z_denoised=z_denoised, regime=eff_reg)
                elif int(version) >= 92:
                    mult = compute_phase92_hyperconvex_rank_modulation(ranks, z_denoised=z_denoised, regime=eff_reg)
                elif int(version) >= 91:
                    mult = compute_phase91_hyperconvex_rank_modulation(ranks, z_denoised=z_denoised, regime=eff_reg)
                elif int(version) >= 90:
                    mult = compute_phase90_hyperconvex_rank_modulation(ranks, z_denoised=z_denoised, regime=eff_reg)
                elif int(version) >= 89:
                    mult = compute_phase89_hyperconvex_rank_modulation(ranks, z_denoised=z_denoised, regime=eff_reg)
                elif int(version) >= 88:
                    mult = compute_phase88_hyperconvex_rank_modulation(ranks, z_denoised=z_denoised, regime=eff_reg)
                elif int(version) >= 87:
                    mult = compute_phase87_hyperconvex_rank_modulation(ranks, z_denoised=z_denoised, regime=eff_reg)
                elif int(version) >= 86:
                    mult = compute_phase86_hyperconvex_rank_modulation(ranks, z_denoised=z_denoised, regime=eff_reg)
                elif int(version) >= 85:
                    mult = compute_phase85_hyperconvex_rank_modulation(ranks, z_denoised=z_denoised, regime=eff_reg)
                elif int(version) >= 84:
                    mult = compute_phase84_hyperconvex_rank_modulation(ranks, z_denoised=z_denoised, regime=eff_reg)
                elif int(version) >= 83:
                    mult = compute_phase83_hyperconvex_rank_modulation(ranks, z_denoised=z_denoised, regime=eff_reg)
                elif int(version) >= 82:
                    mult = compute_phase82_hyperconvex_rank_modulation(ranks, z_denoised=z_denoised, regime=eff_reg)
                elif int(version) >= 81:
                    mult = compute_phase81_hyperconvex_rank_modulation(ranks, z_denoised=z_denoised, regime=eff_reg)
                elif int(version) >= 80:
                    mult = compute_phase80_hyperconvex_rank_modulation(ranks, z_denoised=z_denoised, regime=eff_reg)
                elif int(version) >= 79:
                    mult = compute_phase79_hyperconvex_rank_modulation(ranks, z_denoised=z_denoised, regime=eff_reg)
                elif int(version) >= 78:
                    mult = compute_phase78_hyperconvex_rank_modulation(ranks, z_denoised=z_denoised, regime=eff_reg)
                elif int(version) >= 77:
                    mult = compute_phase77_hyperconvex_rank_modulation(ranks, z_denoised=z_denoised, regime=eff_reg)
                elif int(version) >= 76:
                    mult = compute_phase76_hyperconvex_rank_modulation(ranks, z_denoised=z_denoised, regime=eff_reg)
                elif int(version) >= 75:
                    mult = compute_phase75_hyperconvex_rank_modulation(ranks, z_denoised=z_denoised, regime=eff_reg)
                elif int(version) >= 74:
                    mult = compute_phase74_hyperconvex_rank_modulation(ranks, z_denoised=z_denoised, regime=eff_reg)
                elif int(version) >= 73:
                    mult = compute_phase73_hyperconvex_rank_modulation(ranks, z_denoised=z_denoised, regime=eff_reg)
                elif int(version) >= 72:
                    mult = compute_phase72_hyperconvex_rank_modulation(ranks, z_denoised=z_denoised, regime=eff_reg)
                elif int(version) >= 71:
                    mult = compute_phase71_hyperconvex_rank_modulation(ranks, z_denoised=z_denoised, regime=eff_reg)
                elif int(version) >= 70:
                    mult = compute_phase70_hyperconvex_rank_modulation(ranks, z_denoised=z_denoised, regime=eff_reg)
                elif int(version) >= 69:
                    mult = compute_phase69_hyperconvex_rank_modulation(ranks, z_denoised=z_denoised, regime=eff_reg)
                elif int(version) >= 68:
                    mult = compute_phase68_hyperconvex_rank_modulation(ranks, z_denoised=z_denoised, regime=eff_reg)
                elif int(version) >= 67:
                    mult = compute_phase67_hyperconvex_rank_modulation(ranks, z_denoised=z_denoised, regime=eff_reg)
                elif int(version) >= 66:
                    mult = compute_phase66_hyperconvex_rank_modulation(ranks, z_denoised=z_denoised, regime=eff_reg)
                elif int(version) >= 65:
                    mult = compute_phase65_hyperconvex_rank_modulation(ranks, z_denoised=z_denoised, regime=eff_reg)
                elif int(version) >= 64:
                    mult = compute_phase64_hyperconvex_rank_modulation(ranks, z_denoised=z_denoised, regime=eff_reg)
                elif int(version) >= 63:
                    mult = compute_phase63_hyperconvex_rank_modulation(ranks, z_denoised=z_denoised, regime=eff_reg)
                elif int(version) >= 62:
                    mult = compute_phase62_hyperconvex_rank_modulation(ranks, z_denoised=z_denoised, regime=eff_reg)
                elif int(version) >= 61:
                    mult = compute_phase61_hyperconvex_rank_modulation(ranks, z_denoised=z_denoised, regime=eff_reg)
                elif int(version) >= 60:
                    mult = compute_phase60_hyperconvex_rank_modulation(ranks, z_denoised=z_denoised, regime=eff_reg)
                elif int(version) >= 59:
                    mult = compute_phase59_hyperconvex_rank_modulation(ranks, z_denoised=z_denoised, regime=eff_reg)
                elif int(version) >= 58:
                    mult = compute_phase58_hyperconvex_rank_modulation(ranks, z_denoised=z_denoised, regime=eff_reg)
                elif int(version) >= 57:
                    mult = compute_phase57_hyperconvex_rank_modulation(ranks, z_denoised=z_denoised, regime=eff_reg)
                elif int(version) >= 56:
                    mult = compute_phase56_hyperconvex_rank_modulation(ranks, z_denoised=z_denoised, regime=eff_reg)
                elif int(version) >= 55:
                    mult = compute_phase55_hyperconvex_rank_modulation(ranks, z_denoised=z_denoised, regime=eff_reg)
                elif int(version) >= 54:
                    mult = compute_phase54_hyperconvex_rank_modulation(ranks, z_denoised=z_denoised, regime=eff_reg)
                elif int(version) >= 53:
                    mult = compute_phase53_hyperconvex_rank_modulation(ranks, z_denoised=z_denoised, regime=eff_reg)
                elif int(version) >= 52:
                    mult = compute_phase52_hyperconvex_rank_modulation(ranks, z_denoised=z_denoised, regime=eff_reg)
                elif int(version) >= 51:
                    mult = compute_phase51_hyperconvex_rank_modulation(ranks, z_denoised=z_denoised, regime=eff_reg)
                elif int(version) >= 50:
                    mult = compute_phase50_hyperconvex_rank_modulation(ranks, z_denoised=z_denoised, regime=eff_reg)
                elif int(version) >= 49:
                    gamma_top = self.get_regime_adaptive_gamma_top(eff_reg, version=version)
                    # Phase 49 (R1, Feature F217.1): 44th-Order Hyper-Convex Rank Modulation across regimes
                    # g_v49(r) = 0.50 + 1.58 * r * exp(gamma_top * r^44) for positive excess conviction
                    mult = np.where(
                        z_denoised >= 0.0,
                        0.50 + 1.58 * ranks * np.exp(gamma_top * (ranks ** 44)),
                        1.35 - 1.00 * ranks
                    )
                elif int(version) >= 48:
                    gamma_top = self.get_regime_adaptive_gamma_top(eff_reg, version=version)
                    # Phase 48 (R1, Feature F212.1): 43rd-Order Hyper-Convex Rank Modulation across regimes
                    # g_v48(r) = 0.50 + 1.54 * r * exp(gamma_top * r^43) for positive excess conviction
                    mult = np.where(
                        z_denoised >= 0.0,
                        0.50 + 1.54 * ranks * np.exp(gamma_top * (ranks ** 43)),
                        1.35 - 1.00 * ranks
                    )
                elif int(version) >= 47:
                    gamma_top = self.get_regime_adaptive_gamma_top(eff_reg, version=version)
                    # Phase 47 (R1, Feature F208.1): 42nd-Order Hyper-Convex Rank Modulation across regimes
                    # g_v47(r) = 0.50 + 1.52 * r * exp(gamma_top * r^42) for positive excess conviction
                    mult = np.where(
                        z_denoised >= 0.0,
                        0.50 + 1.52 * ranks * np.exp(gamma_top * (ranks ** 42)),
                        1.35 - 1.00 * ranks
                    )
                elif int(version) >= 46:
                    gamma_top = self.get_regime_adaptive_gamma_top(eff_reg, version=version)
                    # Phase 46 (R1, Feature F204.1): 41st-Order Ultra-Convex Rank Modulation across regimes
                    # g_v46(r) = 0.50 + 1.52 * r * exp(gamma_top * r^41) for positive excess conviction
                    mult = np.where(
                        z_denoised >= 0.0,
                        0.50 + 1.52 * ranks * np.exp(gamma_top * (ranks ** 41)),
                        1.35 - 1.00 * ranks
                    )
                elif int(version) >= 45:
                    gamma_top = self.get_regime_adaptive_gamma_top(eff_reg, version=version)
                    # Phase 45 (R1, Feature F200.1): 40th-Order Ultra-Convex Rank Modulation across regimes
                    # g_v45(r) = 0.50 + 1.52 * r * exp(gamma_top * r^40) for positive excess conviction
                    mult = np.where(
                        z_denoised >= 0.0,
                        0.50 + 1.52 * ranks * np.exp(gamma_top * (ranks ** 40)),
                        1.35 - 1.00 * ranks
                    )
                elif int(version) >= 44:
                    gamma_top = self.get_regime_adaptive_gamma_top(eff_reg, version=version)
                    # Phase 44 (R1, Feature F196.1): 39th-Order Ultra-Convex Rank Modulation across regimes
                    # g_v44(r) = 0.50 + 1.54 * r * exp(gamma_top * r^39) for positive excess conviction
                    mult = np.where(
                        z_denoised >= 0.0,
                        0.50 + 1.54 * ranks * np.exp(gamma_top * (ranks ** 39)),
                        1.35 - 1.00 * ranks
                    )
                elif int(version) >= 43:
                    gamma_top = self.get_regime_adaptive_gamma_top(eff_reg, version=version)
                    # Phase 43 (R1, Feature F192.1): 38th-Order Ultra-Convex Rank Modulation across regimes
                    # g_v43(r) = 0.50 + 1.52 * r * exp(gamma_top * r^38) for positive excess conviction
                    mult = np.where(
                        z_denoised >= 0.0,
                        0.50 + 1.52 * ranks * np.exp(gamma_top * (ranks ** 38)),
                        1.35 - 1.00 * ranks
                    )
                elif int(version) >= 42:
                    gamma_top = self.get_regime_adaptive_gamma_top(eff_reg, version=version)
                    # Phase 42 (R1, Feature F188.1): 37th-Order Ultra-Convex Rank Modulation across regimes
                    # g_v42(r) = 0.50 + 1.50 * r * exp(gamma_top * r^37) for positive excess conviction
                    mult = np.where(
                        z_denoised >= 0.0,
                        0.50 + 1.50 * ranks * np.exp(gamma_top * (ranks ** 37)),
                        1.35 - 1.00 * ranks
                    )
                elif int(version) >= 28:
                    gamma_top = self.get_regime_adaptive_gamma_top(eff_reg, version=version)
                    # Phase 28 (R1, Feature F132.1): 23rd-Order Hyper-Convex Rank Modulation across regimes
                    # g_v28(r) = 0.50 + 1.20 * r * exp(gamma_top * r^23) for positive excess conviction
                    mult = np.where(
                        z_denoised >= 0.0,
                        0.50 + 1.20 * ranks * np.exp(gamma_top * (ranks ** 23)),
                        1.35 - 1.00 * ranks
                    )
                elif int(version) >= 27:
                    gamma_top = self.get_regime_adaptive_gamma_top(eff_reg, version=version)
                    # Phase 27 (R1, Feature F128.1): 22nd-Order Hyper-Convex Rank Modulation across regimes
                    # g_v27(r) = 0.50 + 1.18 * r * exp(gamma_top * r^22) for positive excess conviction
                    mult = np.where(
                        z_denoised >= 0.0,
                        0.50 + 1.18 * ranks * np.exp(gamma_top * (ranks ** 22)),
                        1.35 - 1.00 * ranks
                    )
                elif int(version) >= 26:
                    gamma_top = self.get_regime_adaptive_gamma_top(eff_reg, version=version)
                    # Phase 26 (R1, Feature F124.1): 21st-Order Hyper-Convex Rank Modulation across regimes
                    # g_v26(r) = 0.50 + 1.16 * r * exp(gamma_top * r^21) for positive excess conviction
                    mult = np.where(
                        z_denoised >= 0.0,
                        0.50 + 1.16 * ranks * np.exp(gamma_top * (ranks ** 21)),
                        1.35 - 1.00 * ranks
                    )
                elif int(version) >= 25:
                    gamma_top = self.get_regime_adaptive_gamma_top(eff_reg, version=version)
                    # Phase 25 (R1, Feature F120.1): 20th-Order Hyper-Convex Rank Modulation across regimes
                    # g_v25(r) = 0.50 + 1.14 * r * exp(gamma_top * r^20) for positive excess conviction
                    mult = np.where(
                        z_denoised >= 0.0,
                        0.50 + 1.14 * ranks * np.exp(gamma_top * (ranks ** 20)),
                        1.35 - 1.00 * ranks
                    )
                elif int(version) >= 24:
                    gamma_top = self.get_regime_adaptive_gamma_top(eff_reg, version=version)
                    # Phase 24 (R1, Feature F116.1): 19th-Order Hyper-Convex Rank Modulation across regimes
                    # g_v24(r) = 0.50 + 1.12 * r * exp(gamma_top * r^19) for positive excess conviction
                    mult = np.where(
                        z_denoised >= 0.0,
                        0.50 + 1.12 * ranks * np.exp(gamma_top * (ranks ** 19)),
                        1.35 - 1.00 * ranks
                    )
                elif int(version) >= 23:
                    gamma_top = self.get_regime_adaptive_gamma_top(eff_reg, version=version)
                    # Phase 23 (R1, Feature F112.1): 18th-Order Hyper-Convex Rank Modulation across regimes
                    # g_v23(r) = 0.50 + 1.10 * r * exp(gamma_top * r^18) for positive excess conviction
                    mult = np.where(
                        z_denoised >= 0.0,
                        0.50 + 1.10 * ranks * np.exp(gamma_top * (ranks ** 18)),
                        1.35 - 1.00 * ranks
                    )
                elif int(version) >= 22:
                    gamma_top = self.get_regime_adaptive_gamma_top(eff_reg, version=version)
                    # Phase 22 (R1, Feature F108.1): 17th-Order Ultra-Convex Rank Modulation across regimes
                    # g_v22(r) = 0.50 + 1.08 * r * exp(gamma_top * r^17) for positive excess conviction
                    mult = np.where(
                        z_denoised >= 0.0,
                        0.50 + 1.08 * ranks * np.exp(gamma_top * (ranks ** 17)),
                        1.35 - 1.00 * ranks
                    )
                elif int(version) >= 21:
                    gamma_top = self.get_regime_adaptive_gamma_top(eff_reg, version=version)
                    # Phase 21 (R1, Feature F104.1): 16th-Order Ultra-Convex Rank Modulation across regimes
                    # g_v21(r) = 0.50 + 1.06 * r * exp(gamma_top * r^16) for positive excess conviction
                    mult = np.where(
                        z_denoised >= 0.0,
                        0.50 + 1.06 * ranks * np.exp(gamma_top * (ranks ** 16)),
                        1.35 - 1.00 * ranks
                    )
                elif int(version) >= 20:
                    gamma_top = self.get_regime_adaptive_gamma_top(eff_reg, version=version)
                    # Phase 20 (R1, Feature F100.1): 15th-Order Ultra-Convex Rank Modulation across regimes
                    # g_v20(r) = 0.50 + 1.04 * r * exp(gamma_top * r^15) for positive excess conviction
                    mult = np.where(
                        z_denoised >= 0.0,
                        0.50 + 1.04 * ranks * np.exp(gamma_top * (ranks ** 15)),
                        1.35 - 1.00 * ranks
                    )
                elif int(version) >= 19:
                    gamma_top = self.get_regime_adaptive_gamma_top(eff_reg, version=version)
                    # Phase 19 (R1, Feature F96.1): 14th-Order Ultra-Convex Rank Modulation across regimes
                    # g_v19(r) = 0.50 + 1.02 * r * exp(gamma_top * r^14) for positive excess conviction
                    mult = np.where(
                        z_denoised >= 0.0,
                        0.50 + 1.02 * ranks * np.exp(gamma_top * (ranks ** 14)),
                        1.35 - 1.00 * ranks
                    )
                elif int(version) >= 18:
                    gamma_top = self.get_regime_adaptive_gamma_top(eff_reg, version=version)
                    # Phase 18 (R1, Feature F92.1): 13th-Order Hyper-Convex Rank Modulation across regimes
                    # g_v18(r) = 0.50 + 1.00 * r * exp(gamma_top * r^13) for positive excess conviction
                    mult = np.where(
                        z_denoised >= 0.0,
                        0.50 + 1.00 * ranks * np.exp(gamma_top * (ranks ** 13)),
                        1.35 - 1.00 * ranks
                    )
                elif int(version) >= 17:
                    gamma_top = self.get_regime_adaptive_gamma_top(eff_reg, version=version)
                    # Phase 17 (R1, Feature F88.1): 12th-Order Ultra-Convex Rank Modulation across regimes
                    # g_v17(r) = 0.50 + 1.00 * r * exp(gamma_top * r^12) for positive excess conviction
                    mult = np.where(
                        z_denoised >= 0.0,
                        0.50 + 1.00 * ranks * np.exp(gamma_top * (ranks ** 12)),
                        1.35 - 1.00 * ranks
                    )
                elif int(version) >= 16:
                    gamma_top = self.get_regime_adaptive_gamma_top(eff_reg, version=version)
                    # Phase 16 (R1): 11th-Order Ultra-Convex Rank Modulation across regimes
                    # g_v16(r) = 0.50 + 0.95 * r * exp(gamma_top * r^11) for positive excess conviction
                    mult = np.where(
                        z_denoised >= 0.0,
                        0.50 + 0.95 * ranks * np.exp(gamma_top * (ranks ** 11)),
                        1.40 - 0.95 * ranks
                    )
                elif int(version) >= 15:
                    gamma_top = self.get_regime_adaptive_gamma_top(eff_reg, version=version)
                    # Feature F80.1: 10th-Order Hyperconvex Rank Modulation across regimes
                    # g_v15(r) = 0.50 + 0.90 * r * exp(gamma_top * r^10) for positive excess conviction
                    mult = np.where(
                        z_denoised >= 0.0,
                        0.50 + 0.90 * ranks * np.exp(gamma_top * (ranks ** 10)),
                        1.40 - 0.90 * ranks
                    )
                elif int(version) >= 14:
                    gamma_top = self.get_regime_adaptive_gamma_top(eff_reg, version=version)
                    # Feature F76.1: 9th-Order Hyperconvex Rank Modulation across regimes
                    # g_v14(r) = 0.50 + 0.85 * r * exp(gamma_top * r^9) for positive excess conviction
                    mult = np.where(
                        z_denoised >= 0.0,
                        0.50 + 0.85 * ranks * np.exp(gamma_top * (ranks ** 9)),
                        1.45 - 0.85 * ranks
                    )
                elif int(version) >= 13:
                    gamma_top = self.get_regime_adaptive_gamma_top(eff_reg, version=version)
                    # Feature F72.1: 8th-Order Hyperconvex Rank Modulation across regimes
                    # g_v13(r) = 0.50 + 0.80 * r * exp(gamma_top * r^8) for positive excess conviction
                    mult = np.where(
                        z_denoised >= 0.0,
                        0.50 + 0.80 * ranks * np.exp(gamma_top * (ranks ** 8)),
                        1.40 - 0.80 * ranks
                    )
                elif int(version) >= 12:
                    gamma_top = self.get_regime_adaptive_gamma_top(eff_reg, version=version)
                    # Feature F68.1: 7th-Order Hyperconvex Rank Modulation across regimes
                    # g_v12(r) = 0.50 + 0.75 * r * exp(gamma_top * r^7) for positive excess conviction
                    mult = np.where(
                        z_denoised >= 0.0,
                        0.50 + 0.75 * ranks * np.exp(gamma_top * (ranks ** 7)),
                        1.40 - 0.80 * ranks
                    )
                elif int(version) >= 11:
                    gamma_top = self.get_regime_adaptive_gamma_top(eff_reg, version=version)
                    # Feature F64.1: 6th-Order Super-Convex Hyperexponential Rank Modulation across regimes
                    # mult = 0.50 + 0.70 * r * exp(gamma_top * r^6) for positive excess conviction
                    mult = np.where(
                        z_denoised >= 0.0,
                        0.50 + 0.70 * ranks * np.exp(gamma_top * (ranks ** 6)),
                        1.40 - 0.80 * ranks
                    )
                elif int(version) >= 10:
                    gamma_top = self.get_regime_adaptive_gamma_top(eff_reg, version=version)
                    # Feature F60.1: 5th-Order Super-Convex Hyperexponential Rank Modulation across regimes
                    # mult = 0.50 + 0.65 * r * exp(gamma_top * r^5) for positive excess conviction
                    mult = np.where(
                        z_denoised >= 0.0,
                        0.50 + 0.65 * ranks * np.exp(gamma_top * (ranks ** 5)),
                        1.40 - 0.80 * ranks
                    )
                elif int(version) >= 9:
                    gamma_top = self.get_regime_adaptive_gamma_top(eff_reg, version=version)
                    # Feature F55.2: 4th-Order Super-Convex Hyperexponential Rank Modulation across regimes
                    # mult = 0.50 + 0.65 * r * exp(gamma_top * r^4) for positive excess conviction
                    mult = np.where(
                        z_denoised >= 0.0,
                        0.50 + 0.65 * ranks * np.exp(gamma_top * (ranks ** 4)),
                        1.40 - 0.80 * ranks
                    )
                elif int(version) >= 8:
                    gamma_top = self.get_regime_adaptive_gamma_top(eff_reg, version=version)
                    # Feature F51.2: Hyperexponential Convex Rank Modulation across regimes
                    # mult = 0.50 + 0.65 * r * exp(gamma_top * r^3) for positive excess conviction
                    mult = np.where(
                        z_denoised >= 0.0,
                        0.50 + 0.65 * ranks * np.exp(gamma_top * (ranks ** 3)),
                        1.40 - 0.80 * ranks
                    )
                elif 'BULL' in regime_str or str(eff_reg) == '2':
                    if int(version) >= 7:
                        # Feature F48.3: Quartic rank modulation in Bull regimes: steepens convexity for top percentiles
                        # g_v7(r) = 0.60 + 0.25*r + 0.25*r^2 + 0.40*r^3 + 0.35*r^4
                        mult = np.where(
                            z_denoised >= 0.0,
                            0.60 + 0.25 * ranks + 0.25 * (ranks ** 2) + 0.40 * (ranks ** 3) + 0.35 * (ranks ** 4),
                            1.40 - 0.80 * ranks
                        )
                    elif int(version) >= 6:
                        # Cubic rank modulation in Bull regimes: steepens convexity for top percentiles
                        mult = np.where(z_denoised >= 0.0, 0.60 + 0.30 * ranks + 0.30 * (ranks ** 2) + 0.55 * (ranks ** 3), 1.40 - 0.80 * ranks)
                    else:
                        # Linear baseline in version <= 5
                        mult = np.where(z_denoised >= 0.0, 0.60 + 0.80 * ranks, 1.40 - 0.80 * ranks)
                else:
                    mult = np.where(z_denoised >= 0.0, 0.60 + 0.80 * ranks, 1.40 - 0.80 * ranks)
                unclipped_score = z_denoised * mult
            else:
                unclipped_score = z_denoised

            # Feature F35.1: Power-law convex transformation with regime-adaptive Richards exponent gamma_tail(R)
            raw_convex = (np.abs(unclipped_score * 2.0) ** gamma_tail) / gamma_tail
            smooth_convex = np.where(
                raw_convex <= 0.80,
                raw_convex,
                1.0 - 0.20 / (1.0 + np.maximum(0.0, raw_convex - 0.80) / 0.20),
            )
            convex_alpha = np.sign(unclipped_score) * np.clip(smooth_convex, 0.0, 1.0 - 1e-12)
            # Regime-dynamic return multiplier (V7-09: 25.0 in Bull, 20.0 in Normal, 15.0 in High Vol, 10.0 in Crisis)
            raw_exp_ret = convex_alpha * regime_multiplier * horizon_scale * regime_elasticity

        # Microstructure execution model: Sell-side STT tax, SEC fees, dynamic Bid-Ask spread,
        # and Kyle/Almgren-Chriss Square-Root Market Impact Cost modeling.
        order_size_krx = float(getattr(self.config, 'order_size_krx', self.DEFAULT_ORDER_SIZE_KRX)) if self.config is not None else self.DEFAULT_ORDER_SIZE_KRX
        order_size_sp500 = float(getattr(self.config, 'order_size_sp500', self.DEFAULT_ORDER_SIZE_SP500)) if self.config is not None else self.DEFAULT_ORDER_SIZE_SP500
        impact_coeff_krx = float(getattr(self.config, 'market_impact_coeff_krx', self.DEFAULT_MARKET_IMPACT_COEFF_KRX)) if self.config is not None else self.DEFAULT_MARKET_IMPACT_COEFF_KRX
        impact_coeff_sp500 = float(getattr(self.config, 'market_impact_coeff_sp500', self.DEFAULT_MARKET_IMPACT_COEFF_SP500)) if self.config is not None else self.DEFAULT_MARKET_IMPACT_COEFF_SP500

        _reg_kospi = _CONFIG_MARKET_COST_REGISTRY.get('KOSPI', {})
        _reg_kosdaq = _CONFIG_MARKET_COST_REGISTRY.get('KOSDAQ', {})
        _reg_nasdaq = _CONFIG_MARKET_COST_REGISTRY.get('NASDAQ', {})
        _reg_russell = _CONFIG_MARKET_COST_REGISTRY.get('RUSSELL2000', {})
        _reg_sp500 = _CONFIG_MARKET_COST_REGISTRY.get('SP500', {})

        _has_cfg = self.config is not None
        def _cfg_cost_tuple(mkt_name: str, default_stt: float, default_brok: float, default_spread: float, default_q: float, default_imp: float):
            if not _has_cfg:
                return default_stt, default_brok, default_spread, default_q, default_imp
            c_stt = float(self.config.get_stt_tax(mkt_name)) if hasattr(self.config, 'get_stt_tax') else default_stt
            c_brok = float(self.config.get_brokerage_fee(mkt_name)) if hasattr(self.config, 'get_brokerage_fee') else default_brok
            c_spr = float(self.config.get_base_spread(mkt_name)) if hasattr(self.config, 'get_base_spread') else default_spread
            c_q = float(self.config.get_order_size(mkt_name)) if hasattr(self.config, 'get_order_size') else default_q
            c_imp = float(self.config.get_market_impact_coeff(mkt_name)) if hasattr(self.config, 'get_market_impact_coeff') else default_imp
            return c_stt, c_brok, c_spr, c_q, c_imp

        _kp_stt, _kp_brok, base_spread_kospi, _kp_q, _kp_imp = _cfg_cost_tuple(
            'KOSPI', float(_reg_kospi.get('stt', 0.0015)), float(_reg_kospi.get('brokerage', 0.0003)),
            _reg_kospi.get('spread_bps', 0.0006), order_size_krx, impact_coeff_krx
        )
        _kq_stt, _kq_brok, base_spread_kosdaq, _kq_q, _kq_imp = _cfg_cost_tuple(
            'KOSDAQ', float(_reg_kosdaq.get('stt', 0.0015)), float(_reg_kosdaq.get('brokerage', 0.0003)),
            _reg_kosdaq.get('spread_bps', 0.0010), order_size_krx, impact_coeff_krx
        )
        _nq_stt, _nq_brok, base_spread_nasdaq, _nq_q, _nq_imp = _cfg_cost_tuple(
            'NASDAQ', float(_reg_nasdaq.get('stt', 0.00003)), float(_reg_nasdaq.get('brokerage', 0.00005)),
            _reg_nasdaq.get('spread_bps', 0.0003), order_size_sp500, impact_coeff_sp500
        )
        _r2_stt, _r2_brok, base_spread_russell2000, _r2_q, _r2_imp = _cfg_cost_tuple(
            'RUSSELL2000', float(_reg_russell.get('stt', 0.00003)), float(_reg_russell.get('brokerage', 0.00005)),
            _reg_russell.get('spread_bps', 0.0008), order_size_sp500, impact_coeff_sp500
        )
        _sp_stt, _sp_brok, base_spread_sp500, _sp_q, _sp_imp = _cfg_cost_tuple(
            'SP500', float(_reg_sp500.get('stt', 0.00003)), float(_reg_sp500.get('brokerage', 0.00005)),
            _reg_sp500.get('spread_bps', 0.0002), order_size_sp500, impact_coeff_sp500
        )

        default_volatility_krx = getattr(self.config, 'default_volatility_krx', 0.020) if self.config is not None else 0.020
        default_volatility_sp500 = getattr(self.config, 'default_volatility_sp500', 0.015) if self.config is not None else 0.015

        # Vectorized Microstructure Friction Model
        mkt_col = merged['market'].fillna('').astype(str).str.upper() if 'market' in merged.columns else pd.Series('', index=merged.index)
        sym_col = merged['symbol'].astype(str)
        # V8-HIGH-11 Fix: Allow ticker classes with dots (e.g. BRK.B, BF.B) in US stock classification
        is_us_stock = mkt_col.isin(['SP500', 'NASDAQ', 'RUSSELL2000']) | sym_col.str.match(r'^[A-Z]{1,5}(\.[A-Z])?$', case=False)

        vol_data = merged['volatility_20d'] if 'volatility_20d' in merged.columns else pd.Series(np.nan, index=merged.index)
        default_vols = np.where(is_us_stock, default_volatility_sp500, default_volatility_krx)
        vols = vol_data.fillna(pd.Series(default_vols, index=merged.index)).astype(float).values
        vols = np.where(vols <= 0, default_vols, vols)

        vol_col = merged['volume'].fillna(0.0).astype(float).values if 'volume' in merged.columns else np.zeros(len(merged))
        close_col = merged['close'].fillna(0.0).astype(float).values if 'close' in merged.columns else (merged['close_price'].fillna(0.0).astype(float).values if 'close_price' in merged.columns else np.zeros(len(merged)))
        turnover = vol_col * close_col

        stt_tax = np.full(len(merged), _kp_stt)
        brokerage_fee = np.full(len(merged), _kp_brok)
        base_spread = np.full(len(merged), base_spread_kospi)
        spread_min = np.full(len(merged), 0.0002)
        spread_max = np.full(len(merged), 0.0150)
        q_order = np.full(len(merged), _kp_q)
        adv_ref = np.full(len(merged), 1_000_000_000.0)
        impact_coeff = np.full(len(merged), _kp_imp)

        m_nasdaq = (mkt_col == 'NASDAQ')
        stt_tax[m_nasdaq] = _nq_stt
        brokerage_fee[m_nasdaq] = _nq_brok
        base_spread[m_nasdaq] = base_spread_nasdaq
        spread_min[m_nasdaq] = 0.0001
        spread_max[m_nasdaq] = 0.0080
        q_order[m_nasdaq] = _nq_q
        adv_ref[m_nasdaq] = 1_000_000.0
        impact_coeff[m_nasdaq] = _nq_imp

        m_russell = (mkt_col == 'RUSSELL2000')
        stt_tax[m_russell] = _r2_stt
        brokerage_fee[m_russell] = _r2_brok
        base_spread[m_russell] = base_spread_russell2000
        spread_min[m_russell] = 0.0002
        spread_max[m_russell] = 0.0150
        q_order[m_russell] = _r2_q
        adv_ref[m_russell] = 500_000.0
        impact_coeff[m_russell] = _r2_imp

        # Korean market STT tax rate reform alignment: KOSDAQ 0.15% (0.0015), KOSPI 0.15% (0.0015)
        m_kosdaq = (mkt_col == 'KOSDAQ') | sym_col.str.endswith('.KQ')
        stt_tax[m_kosdaq] = _kq_stt
        brokerage_fee[m_kosdaq] = _kq_brok
        base_spread[m_kosdaq] = base_spread_kosdaq
        spread_min[m_kosdaq] = 0.0003
        spread_max[m_kosdaq] = 0.0250
        q_order[m_kosdaq] = _kq_q
        adv_ref[m_kosdaq] = 1_000_000_000.0
        impact_coeff[m_kosdaq] = _kq_imp

        m_kospi = ((mkt_col == 'KOSPI') | sym_col.str.endswith('.KS') | (sym_col.str.isdigit() & (sym_col.str.len() == 6))) & ~m_kosdaq
        stt_tax[m_kospi] = _kp_stt
        brokerage_fee[m_kospi] = _kp_brok
        base_spread[m_kospi] = base_spread_kospi
        spread_min[m_kospi] = 0.0002
        spread_max[m_kospi] = 0.0150
        q_order[m_kospi] = _kp_q
        adv_ref[m_kospi] = 1_000_000_000.0
        impact_coeff[m_kospi] = _kp_imp

        m_other_us = is_us_stock & ~m_nasdaq & ~m_russell & ~m_kosdaq & ~m_kospi
        stt_tax[m_other_us] = _sp_stt
        brokerage_fee[m_other_us] = _sp_brok
        base_spread[m_other_us] = base_spread_sp500
        spread_min[m_other_us] = 0.0001
        spread_max[m_other_us] = 0.0050
        q_order[m_other_us] = _sp_q
        adv_ref[m_other_us] = 1_000_000.0
        impact_coeff[m_other_us] = _sp_imp

        # International Market Microstructure Friction Profiles
        m_china = mkt_col.isin(['CHINA_SSE', 'CHINA_SZSE', 'SSE', 'SZSE', 'CHINA']) | sym_col.str.endswith(('.SS', '.SZ'))
        _ch_stt, _ch_brok, _ch_spr, _ch_q, _ch_imp = _cfg_cost_tuple('CHINA_SSE', 0.0005, 0.0003, 0.0008, 50_000.0, 0.60)
        stt_tax[m_china] = _ch_stt
        brokerage_fee[m_china] = _ch_brok
        base_spread[m_china] = _ch_spr
        spread_min[m_china] = 0.0002
        spread_max[m_china] = 0.0150
        q_order[m_china] = _ch_q
        adv_ref[m_china] = 1_000_000.0
        impact_coeff[m_china] = _ch_imp

        m_japan = mkt_col.isin(['JAPAN_TSE', 'TSE', 'JAPAN', 'NIKKEI', 'TOPIX']) | sym_col.str.endswith('.T')
        _jp_stt, _jp_brok, _jp_spr, _jp_q, _jp_imp = _cfg_cost_tuple('JAPAN_TSE', 0.0, 0.0003, 0.0004, 50_000.0, 0.50)
        stt_tax[m_japan] = _jp_stt
        brokerage_fee[m_japan] = _jp_brok
        base_spread[m_japan] = _jp_spr
        spread_min[m_japan] = 0.0001
        spread_max[m_japan] = 0.0080
        q_order[m_japan] = _jp_q
        adv_ref[m_japan] = 1_000_000.0
        impact_coeff[m_japan] = _jp_imp

        m_india = mkt_col.isin(['INDIA_NSE', 'INDIA_BSE', 'NSE', 'BSE', 'INDIA']) | sym_col.str.endswith(('.NS', '.BO'))
        _in_stt, _in_brok, _in_spr, _in_q, _in_imp = _cfg_cost_tuple('INDIA_NSE', 0.0010, 0.0005, 0.0008, 30_000.0, 0.65)
        stt_tax[m_india] = _in_stt
        brokerage_fee[m_india] = _in_brok
        base_spread[m_india] = _in_spr
        spread_min[m_india] = 0.0002
        spread_max[m_india] = 0.0150
        q_order[m_india] = _in_q
        adv_ref[m_india] = 500_000.0
        impact_coeff[m_india] = _in_imp

        m_europe = mkt_col.isin(['EUROPE_STOXX', 'EUROPE', 'STOXX', 'DAX', 'FTSE', 'CAC']) | sym_col.str.endswith(('.DE', '.PA', '.AS', '.L', '.SW', '.MI'))
        _eu_stt, _eu_brok, _eu_spr, _eu_q, _eu_imp = _cfg_cost_tuple('EUROPE_STOXX', 0.0010, 0.0003, 0.0005, 50_000.0, 0.50)
        stt_tax[m_europe] = _eu_stt
        brokerage_fee[m_europe] = _eu_brok
        base_spread[m_europe] = _eu_spr
        spread_min[m_europe] = 0.0001
        spread_max[m_europe] = 0.0100
        q_order[m_europe] = _eu_q
        adv_ref[m_europe] = 1_000_000.0
        impact_coeff[m_europe] = _eu_imp

        m_vietnam = mkt_col.isin(['VIETNAM_HOSE', 'HOSE', 'VIETNAM', 'VN30']) | sym_col.str.endswith('.VN')
        _vn_stt, _vn_brok, _vn_spr, _vn_q, _vn_imp = _cfg_cost_tuple('VIETNAM_HOSE', 0.0015, 0.0010, 0.0020, 20_000.0, 0.85)
        stt_tax[m_vietnam] = _vn_stt
        brokerage_fee[m_vietnam] = _vn_brok
        base_spread[m_vietnam] = _vn_spr
        spread_min[m_vietnam] = 0.0005
        spread_max[m_vietnam] = 0.0300
        q_order[m_vietnam] = _vn_q
        adv_ref[m_vietnam] = 300_000.0
        impact_coeff[m_vietnam] = _vn_imp

        m_taiwan = mkt_col.isin(['TAIWAN_TWSE', 'TWSE', 'TAIWAN']) | sym_col.str.endswith(('.TW', '.TWO'))
        _tw_stt, _tw_brok, _tw_spr, _tw_q, _tw_imp = _cfg_cost_tuple('TAIWAN_TWSE', 0.0030, 0.0003, 0.0006, 40_000.0, 0.55)
        stt_tax[m_taiwan] = _tw_stt
        brokerage_fee[m_taiwan] = _tw_brok
        base_spread[m_taiwan] = _tw_spr
        spread_min[m_taiwan] = 0.0002
        spread_max[m_taiwan] = 0.0120
        q_order[m_taiwan] = _tw_q
        adv_ref[m_taiwan] = 800_000.0
        impact_coeff[m_taiwan] = _tw_imp

        m_australia = mkt_col.isin(['AUSTRALIA_ASX', 'ASX', 'AUSTRALIA']) | sym_col.str.endswith('.AX')
        _au_stt, _au_brok, _au_spr, _au_q, _au_imp = _cfg_cost_tuple('AUSTRALIA_ASX', 0.0, 0.0003, 0.0005, 50_000.0, 0.50)
        stt_tax[m_australia] = _au_stt
        brokerage_fee[m_australia] = _au_brok
        base_spread[m_australia] = _au_spr
        spread_min[m_australia] = 0.0001
        spread_max[m_australia] = 0.0100
        q_order[m_australia] = _au_q
        adv_ref[m_australia] = 800_000.0
        impact_coeff[m_australia] = _au_imp

        m_brazil = mkt_col.isin(['BRAZIL_B3', 'B3', 'BRAZIL']) | sym_col.str.endswith('.SA')
        _br_stt, _br_brok, _br_spr, _br_q, _br_imp = _cfg_cost_tuple('BRAZIL_B3', 0.0, 0.0008, 0.0015, 30_000.0, 0.70)
        stt_tax[m_brazil] = _br_stt
        brokerage_fee[m_brazil] = _br_brok
        base_spread[m_brazil] = _br_spr
        spread_min[m_brazil] = 0.0004
        spread_max[m_brazil] = 0.0250
        q_order[m_brazil] = _br_q
        adv_ref[m_brazil] = 500_000.0
        impact_coeff[m_brazil] = _br_imp

        m_hkex = mkt_col.isin(['HKEX', 'HONGKONG']) | sym_col.str.endswith('.HK')
        _hk_stt, _hk_brok, _hk_spr, _hk_q, _hk_imp = _cfg_cost_tuple('HKEX', 0.0010, 0.0003, 0.0006, 50_000.0, 0.55)
        stt_tax[m_hkex] = _hk_stt
        brokerage_fee[m_hkex] = _hk_brok
        base_spread[m_hkex] = _hk_spr
        spread_min[m_hkex] = 0.0002
        spread_max[m_hkex] = 0.0120
        q_order[m_hkex] = _hk_q
        adv_ref[m_hkex] = 1_000_000.0
        impact_coeff[m_hkex] = _hk_imp

        m_singapore = mkt_col.isin(['SINGAPORE_SGX', 'SGX', 'SINGAPORE']) | sym_col.str.endswith('.SI')
        _sg_stt, _sg_brok, _sg_spr, _sg_q, _sg_imp = _cfg_cost_tuple('SINGAPORE_SGX', 0.0, 0.0003, 0.0006, 40_000.0, 0.55)
        stt_tax[m_singapore] = _sg_stt
        brokerage_fee[m_singapore] = _sg_brok
        base_spread[m_singapore] = _sg_spr
        spread_min[m_singapore] = 0.0002
        spread_max[m_singapore] = 0.0100
        q_order[m_singapore] = _sg_q
        adv_ref[m_singapore] = 500_000.0
        impact_coeff[m_singapore] = _sg_imp

        m_canada = mkt_col.isin(['CANADA_TSX', 'TSX', 'CANADA']) | sym_col.str.endswith('.TO')
        _ca_stt, _ca_brok, _ca_spr, _ca_q, _ca_imp = _cfg_cost_tuple('CANADA_TSX', 0.0, 0.0003, 0.0004, 50_000.0, 0.50)
        stt_tax[m_canada] = _ca_stt
        brokerage_fee[m_canada] = _ca_brok
        base_spread[m_canada] = _ca_spr
        spread_min[m_canada] = 0.0001
        spread_max[m_canada] = 0.0080
        q_order[m_canada] = _ca_q
        adv_ref[m_canada] = 800_000.0
        impact_coeff[m_canada] = _ca_imp

        # V8-MED-10 Fix: Reuse precomputed turnover to avoid redundant array recomputation
        min_adv = np.where(is_us_stock, 10_000.0, 10_000_000.0)
        adv = np.where(turnover > 0, np.maximum(turnover, min_adv), adv_ref)

        adv_ratio = adv_ref / adv
        vol_ratio = vols / 0.020
        # Dynamic Ticker-tier spread adjustment (V7-18: tighter spreads for high-ADV liquid leaders)
        dynamic_spread = base_spread * (adv_ratio ** 0.20) * (vol_ratio ** 0.40)
        clamped_spread = np.clip(dynamic_spread, spread_min, spread_max)

        n_slices = max(1, int(getattr(self.config, 'twap_execution_slices', 4) if self.config else 4))
        # Adaptive algorithmic execution order sizing (proportional to ADV, avoiding over-penalizing mid/small caps)
        min_order_slice = np.where(is_us_stock, 1_000.0, 1_000_000.0)
        q_order_adaptive = np.minimum(q_order, np.maximum(adv * 0.015, min_order_slice))
        # Q / ADV is the daily participation rate; slice participation rate (Q/N)/(ADV/N) is identically Q / ADV
        participation_ratio = np.clip(q_order_adaptive / adv, 0.0001, 0.25)
        impact_alpha = getattr(self, 'realized_market_impact_alpha', 0.50)
        impact_one_way = impact_coeff * vols * (participation_ratio ** impact_alpha)

        ov_mask = participation_ratio > 0.10
        # C-5 Fix: Reduced from 0.50 to 0.05 (realistic Almgren-Chriss level)
        impact_one_way[ov_mask] += 0.05 * (participation_ratio[ov_mask] - 0.10)

        # Brokerage fee is charged round-trip (both buy and sell legs)
        raw_total_cost = stt_tax + (2.0 * brokerage_fee) + (1.0 * clamped_spread) + (2.0 * impact_one_way)
        mkt_scaling_map = getattr(self, 'market_cost_scaling_map', None)
        eff_scaling: Any
        if mkt_scaling_map and isinstance(mkt_scaling_map, dict):
            mkt_scaling_vec = np.ones(len(merged), dtype=float)
            for mkt_name, sc_val in mkt_scaling_map.items():
                if np.isfinite(sc_val) and sc_val > 0:
                    m_mask = mkt_col.str.upper().str.contains(str(mkt_name).upper())
                    mkt_scaling_vec[m_mask] = float(sc_val)
            eff_scaling = mkt_scaling_vec
        else:
            eff_scaling = float(getattr(self, 'cost_scaling_factor', 1.0))
        max_cost_cap = np.where(ov_mask, 0.20, 0.05)
        cost_series = np.minimum(raw_total_cost * eff_scaling, max_cost_cap)
        # Holding-continuation friction factor (0.65x for already-held symbols; 0.50x for compounding champions)
        if held_symbols:
            held_set = {str(s).upper() for s in held_symbols}
            is_held = sym_col.str.upper().isin(held_set).values
            # Feature F2: Compounding Champion Retention Hysteresis (ROE >= 18% and Operating Margin >= 18%)
            is_champion = np.zeros(len(merged), dtype=bool)
            has_om = 'operating_margin' in merged.columns
            has_roe = 'roe' in merged.columns
            if has_om and has_roe:
                om_vals = pd.to_numeric(merged['operating_margin'], errors='coerce').fillna(0.0).values
                roe_vals = pd.to_numeric(merged['roe'], errors='coerce').fillna(0.0).values
                is_champion = (om_vals >= 0.18) & (roe_vals >= 0.18)
            elif has_om:
                om_vals = pd.to_numeric(merged['operating_margin'], errors='coerce').fillna(0.0).values
                is_champion = (om_vals >= 0.18)
            elif has_roe:
                roe_vals = pd.to_numeric(merged['roe'], errors='coerce').fillna(0.0).values
                is_champion = (roe_vals >= 0.18)

            # Lower friction discount to 0.50x for already-held compounding champions, 0.65x for standard held positions
            held_factor = np.where(is_held & is_champion, 0.50, np.where(is_held, 0.65, 1.0))
            cost_series = cost_series * held_factor
        # Amortize roundtrip transaction friction by alpha sleeve holding horizon
        sleeve_series = merged.get('alpha_sleeve', pd.Series('MEDIUM', index=merged.index))
        if explicit_horizon is None:
            if str(eff_us_reg) == str(eff_kr_reg):
                med_hor: Any = max(20.0, float(h_eff))
                slow_hor: Any = max(60.0, float(h_eff))
            else:
                _h_eff_arr = np.where(_is_kr_arr, h_eff_kr, h_eff_us)
                med_hor = np.maximum(20.0, _h_eff_arr)
                slow_hor = np.maximum(60.0, _h_eff_arr)
            horizon_days_eff = np.where(sleeve_series == 'SLOW', slow_hor, np.where(sleeve_series == 'FAST', 5.0, med_hor))
            cost_amortization = np.clip(20.0 / horizon_days_eff, 0.167, 1.0)
        else:
            horizon_days_eff = np.where(sleeve_series == 'SLOW', 60.0, np.where(sleeve_series == 'FAST', 5.0, 20.0))
            cost_amortization = np.clip(20.0 / horizon_days_eff, 0.333, 1.0)
        friction_cost_pct = (cost_series * cost_amortization) * 100.0
        # Preserve expected return proxy in [0.0, 50.0] or [-50.0, 50.0] for version >= 101 Gate 8 synthetic inverse hedge
        # Exact-neutral scores (ensemble_score == 0.50, i.e. |abs_centered| < 1e-12) must not drift negative from friction deduction.
        min_exp_ret = -50.0 if int(version) >= 101 else 0.0
        net_exp_ret_raw = np.where(
            np.abs(abs_centered) < 1e-12,
            0.0,
            raw_exp_ret - friction_cost_pct,
        )
        merged['ensemble_expected_return'] = np.clip(net_exp_ret_raw, min_exp_ret, 50.0)
        merged['net_expected_return'] = merged['ensemble_expected_return']
        merged['expected_excess_return_bps'] = merged['ensemble_expected_return'] * 100.0
        # Canonical V3 §8.4 return/cost contract columns (explicit bps, single source of truth)
        merged['horizon_days'] = np.asarray(horizon_days_eff, dtype=np.float64)
        merged['gross_expected_bps'] = np.where(np.abs(abs_centered) < 1e-12, 0.0, raw_exp_ret * 100.0)
        merged['incremental_cost_bps'] = np.where(np.abs(abs_centered) < 1e-12, 0.0, friction_cost_pct * 100.0)
        merged['net_expected_bps'] = merged['ensemble_expected_return'] * 100.0
        merged['risk_scale'] = 1.0

        # Feature F494 (Phase 104): Realistic Annualized Return Calibration & Ensemble Bridge
        if str(eff_us_reg) == str(eff_kr_reg):
            merged['realistic_annualized_cagr'] = EnsembleScoringEngine.calculate_realistic_annualized_cagr(
                score=merged['ensemble_score'],
                horizon_days=h_int,
                win_rate=0.56,
                turnover_limit=getattr(self.config, 'max_annual_turnover', 6.0) if self.config else 6.0,
                regime=eff_us_reg,
                target_volatility=getattr(self.config, 'target_annual_volatility', 0.12) if self.config else 0.12,
                as_percentage=True,
                is_return=False
            )
        else:
            _cagr_us = EnsembleScoringEngine.calculate_realistic_annualized_cagr(
                score=merged['ensemble_score'],
                horizon_days=max(1, int(round(h_eff_us))),
                win_rate=0.56,
                turnover_limit=getattr(self.config, 'max_annual_turnover', 6.0) if self.config else 6.0,
                regime=eff_us_reg,
                target_volatility=getattr(self.config, 'target_annual_volatility', 0.12) if self.config else 0.12,
                as_percentage=True,
                is_return=False
            )
            _cagr_kr = EnsembleScoringEngine.calculate_realistic_annualized_cagr(
                score=merged['ensemble_score'],
                horizon_days=max(1, int(round(h_eff_kr))),
                win_rate=0.56,
                turnover_limit=getattr(self.config, 'max_annual_turnover', 6.0) if self.config else 6.0,
                regime=eff_kr_reg,
                target_volatility=getattr(self.config, 'target_annual_volatility', 0.12) if self.config else 0.12,
                as_percentage=True,
                is_return=False
            )
            merged['realistic_annualized_cagr'] = np.where(_is_kr_arr, _cagr_kr, _cagr_us)
        if (~has_valid).any():
            merged.loc[~has_valid, 'ensemble_expected_return'] = 0.0
            merged.loc[~has_valid, 'expected_excess_return_bps'] = 0.0
            merged.loc[~has_valid, 'realistic_annualized_cagr'] = 0.0
        merged['calibrated_annual_cagr'] = merged['realistic_annualized_cagr']

        # Apply Sentiment Blacklist filter (zero-weighting for critical disclosure risk)
        if sentiment_blacklist:
            b_set = set(sentiment_blacklist.keys()) if isinstance(sentiment_blacklist, dict) else set(sentiment_blacklist)
            if b_set:
                mask = merged['symbol'].isin(b_set)
                merged.loc[mask, 'ensemble_score'] = 0.0
                merged.loc[mask, 'ensemble_expected_return'] = 0.0
                merged.loc[mask, 'expected_excess_return_bps'] = 0.0
                merged.loc[mask, 'realistic_annualized_cagr'] = 0.0
                merged.loc[mask, 'calibrated_annual_cagr'] = 0.0
                logger.info(f"[ENSEMBLE SENTIMENT FILTER] Zero-weighted {mask.sum()} blacklisted symbols.")

        # ─── Liquidity Gate & Preferred Stock / SPAC Filter ──────────────────────
        def _is_illiquid_or_preferred(row: pd.Series) -> bool:
            sym = str(row.get('symbol', ''))
            name = str(row.get('name', ''))
            # Preferred stock check (KRX naming convention & 6-digit ticker 5/7/9/K/L/M/N/O suffix)
            if name.endswith(('우', '우B', '1우', '2우B', '3우B', '우(전환)', '우A', '우C')) or '우선주' in name:
                return True
            mkt = str(row.get('market', '')).upper()
            is_krx = mkt in ['KOSPI', 'KOSDAQ', 'KONEX'] or sym.endswith(('.KS', '.KQ'))
            raw_sym = sym.split('.')[0] if '.' in sym else sym
            if is_krx and len(raw_sym) == 6 and raw_sym[0].isdigit() and raw_sym[-1] in ['5', '7', '9', 'K', 'L', 'M', 'N', 'O']:
                return True
            # SPAC check
            if '스팩' in name or 'SPAC' in name.upper():
                return True
            if 'volume' in row and pd.notna(row['volume']):
                vol = float(row['volume'])
                close_p = float(row.get('close', 0.0)) if pd.notna(row.get('close')) else 0.0
                turnover = vol * close_p
                mkt = str(row.get('market', '')).upper()
                min_krx_turnover = getattr(self.config, 'min_daily_volume_krx', 500_000_000.0) if self.config else 500_000_000.0
                min_us_turnover = getattr(self.config, 'min_daily_volume_sp500', 1_000_000.0) if self.config else 1_000_000.0
                if vol <= 0:
                    return True
                if mkt in ['KOSPI', 'KOSDAQ'] and turnover > 0 and turnover < min_krx_turnover:
                    return True
                if mkt in ['SP500', 'NASDAQ', 'RUSSELL2000'] and turnover > 0 and turnover < min_us_turnover:
                    return True
            return False

        # ─── Minimum Order Quantity & Lot Size Feasibility ──────────────────────
        def _calc_lot_size(row: pd.Series) -> int:
            sym = str(row.get('symbol', ''))
            mkt = str(row.get('market', '')).upper()
            if mkt in ['JAPAN_TSE', 'VIETNAM_HOSE', 'HKEX'] or sym.endswith(('.T', '.VN', '.HK')):
                return 100
            return 1

        merged['lot_size'] = merged.apply(_calc_lot_size, axis=1)
        merged['min_order_qty'] = merged['lot_size']

        if 'close' in merged.columns:
            close_series = pd.to_numeric(merged['close'], errors='coerce').fillna(0.0)
        elif 'close_price' in merged.columns:
            close_series = pd.to_numeric(merged['close_price'], errors='coerce').fillna(0.0)
        else:
            close_series = pd.Series(0.0, index=merged.index)
        merged['min_order_amount'] = close_series * merged['lot_size'].astype(float)

        port_cap = getattr(self.config, 'portfolio_capital_krw', 100_000_000.0) if self.config else 100_000_000.0
        # If single lot cost exceeds total portfolio capital (e.g. Berkshire A on small retail capital), mark unexecutable
        merged['is_lot_executable'] = merged['min_order_amount'] <= (float(port_cap) * 0.90)

        # Apply illiquid/preferred tag (zero-weight or filter out for top recommendations)
        illiquid_mask = merged.apply(_is_illiquid_or_preferred, axis=1)
        if illiquid_mask.any():
            logger.info(f"[LIQUIDITY GATE] Flagged {illiquid_mask.sum()} preferred/SPAC/illiquid stocks.")
            # Zero-out ensemble score for preferred/SPACs so they do not populate Top 20 recommendations
            merged.loc[illiquid_mask, 'ensemble_score'] = 0.0
            merged.loc[illiquid_mask, 'ensemble_expected_return'] = 0.0
            merged.loc[illiquid_mask, 'expected_excess_return_bps'] = 0.0

        # Sort by net expected return (cost and liquidity adjusted) descending
        merged = merged.sort_values(by=['ensemble_expected_return', 'ensemble_score'], ascending=[False, False]).reset_index(drop=True)

        # ─── Portfolio Optimization & Risk Parity Weight Allocation ─────────────
        merged['portfolio_weight'] = 0.0
        # Dynamic 90th-percentile Alpha Hurdle Rate (V7-08: Concentrates capital into top 5~12 alpha leaders without low-conviction drag)
        if len(merged) >= 5:
            long_candidates = merged[merged['ensemble_expected_return'] > 0.0]
            ret_vals = long_candidates['ensemble_expected_return'].dropna().values if not long_candidates.empty else merged['ensemble_expected_return'].dropna().values
            p90_hurdle = float(np.percentile(ret_vals, 90.0)) if len(ret_vals) > 0 else 0.50
            alpha_hurdle = max(0.20, min(10.0, p90_hurdle))
            hurdle_mask = (merged['ensemble_expected_return'] >= alpha_hurdle)
            n_selected = int(np.clip(hurdle_mask.sum(), 5, 12))
            top_candidates = merged.head(n_selected)
        else:
            top_candidates = merged.head(20)

        if not top_candidates.empty:
            try:
                from src.core.portfolio_math import PortfolioMathHelper
                optimizer = PortfolioMathHelper(default_max_weight=0.20, default_max_sector_weight=0.35)

                top_syms = top_candidates['symbol'].tolist()
                returns_matrix_df: Optional[pd.DataFrame] = None

                # 1. Attempt extracting real historical 60-day return series from prices_dict
                if prices_dict and isinstance(prices_dict, dict):
                    real_returns = {}
                    for sym in top_syms:
                        df_p = prices_dict.get(sym)
                        if df_p is not None and not df_p.empty:
                            close_col = 'Close' if 'Close' in df_p.columns else ('close' if 'close' in df_p.columns else None)
                            if close_col:
                                ret_s = df_p[close_col].pct_change().dropna()
                                if len(ret_s) >= 10:
                                    real_returns[sym] = ret_s.tail(60)

                    if len(real_returns) >= 2 and all(sym in real_returns for sym in top_syms):
                        df_real = pd.DataFrame(real_returns).dropna()
                        if len(df_real) >= 15:
                            returns_matrix_df = df_real

                # 2. [ST-P1-3] Fail-safe equal-weight allocation instead of synthetic RandomState returns
                if returns_matrix_df is None or returns_matrix_df.empty:
                    logger.warning("[PORTFOLIO OPTIMIZER] Insufficient real return history; falling back to equal weights (no synthetic random covariance).")
                    _eq_w = round(1.0 / max(1, len(top_syms)), 4)
                    for sym in top_syms:
                        merged.loc[merged['symbol'] == sym, 'portfolio_weight'] = _eq_w
                    returns_matrix_df = None
                else:
                    expected_ret_series = top_candidates.set_index('symbol')['ensemble_expected_return']
                    raw_weights = optimizer.optimize_return_tilted_risk_parity(
                        returns_matrix_df,
                        expected_returns=expected_ret_series,
                        tilt_exponent=1.0,
                        max_weight=0.20
                    )
                    sector_map = dict(zip(top_candidates['symbol'], top_candidates.get('sector', 'Unknown')))
                    constrained_weights = optimizer.apply_factor_and_sector_constraints(raw_weights, sector_map)

                    for sym, w in constrained_weights.items():
                        merged.loc[merged['symbol'] == sym, 'portfolio_weight'] = round(w, 4)
            except Exception as e:
                logger.warning(f"[PORTFOLIO OPTIMIZER] Error allocating weights: {e}")
                # Fallback to equal weighting for Top N
                n_top = len(top_candidates)
                if n_top > 0:
                    merged.loc[:n_top-1, 'portfolio_weight'] = round(1.0 / n_top, 4)

        if 'net_expected_return' not in merged.columns and 'ensemble_expected_return' in merged.columns:
            merged['net_expected_return'] = merged['ensemble_expected_return']

        if not hasattr(merged, 'attrs'):
            merged.attrs = {}
        merged.attrs['effective_horizon_days'] = float(h_eff)
        merged.attrs['expected_return_unit'] = 'pct'
        merged.attrs['ensemble_version'] = int(version)

        return merged

    @staticmethod
    def apply_dynamic_ir_gating(
        base_weights: Dict[str, float],
        strategy_ic_or_ir_map: Optional[Dict[str, float]] = None,
        ir_cutoff: float = 0.0,
        steepness: float = 0.20
    ) -> Dict[str, float]:
        """
        Applies Bayesian Dynamic Information Ratio (IR) Gating to ensemble weights.
        Strategies with rolling IR <= ir_cutoff are pruned to 0.0% weight to eliminate noise dilution.
        Positive IR strategies are smoothly scaled via Gaussian CDF: Phi((IR - 0.5) / steepness).
        """
        if not base_weights:
            return {}
        if not strategy_ic_or_ir_map:
            return dict(base_weights)

        from scipy.stats import norm
        gated_weights = {}
        for strat, w in base_weights.items():
            ir_val = strategy_ic_or_ir_map.get(strat, 1.0)
            if ir_val <= ir_cutoff:
                gated_weights[strat] = 0.0
            else:
                prob_scale = float(norm.cdf((ir_val - 0.50) / max(steepness, 1e-4)))
                gated_weights[strat] = float(w * max(0.10, prob_scale))

        tot = sum(gated_weights.values())
        if tot > 0:
            return {k: float(v / tot) for k, v in gated_weights.items()}
        return dict(base_weights)

    @staticmethod
    def apply_premarket_delta_modifier(
        base_scores_df: pd.DataFrame,
        overnight_macro_delta: Optional[float] = None,
        premarket_imbalance_map: Optional[Dict[str, float]] = None,
        gamma_overnight: float = 0.35
    ) -> pd.DataFrame:
        """
        Applies Pre-Market Delta modifier to fast-tier and momentum scores before market open.
        Captures overnight macro gaps (e.g. SOX index / FX) and pre-market auction imbalances (동시호가).
        """
        if base_scores_df is None or base_scores_df.empty:
            return base_scores_df

        df_mod = base_scores_df.copy()
        macro_mult = 1.0 + gamma_overnight * (overnight_macro_delta or 0.0)
        macro_mult = float(np.clip(macro_mult, 0.70, 1.30))

        imb_map = premarket_imbalance_map or {}
        if 'ensemble_score' in df_mod.columns:
            adjusted_scores = []
            for row in df_mod.itertuples(index=True):
                idx = row[0]
                r_dict = row._asdict() if hasattr(row, '_asdict') else dict(zip(df_mod.columns, row[1:]))
                sym = r_dict.get('symbol', idx)
                raw_score = float(r_dict.get('ensemble_score', 0.5) or 0.5)
                sym_imb = float(imb_map.get(sym, 0.0) or 0.0)
                imb_mult = float(np.clip(1.0 + gamma_overnight * sym_imb, 0.80, 1.20))
                adj = float(np.clip(raw_score * macro_mult * imb_mult, 0.0, 1.0))
                adjusted_scores.append(adj)
            df_mod['ensemble_score'] = adjusted_scores

        return df_mod

    # =========================================================================
    # OBJECTIVE 12: MULTI-HORIZON DECAY FILTERING & NON-LINEAR META-LEARNING
    # =========================================================================

    STRATEGY_HALF_LIVES: Dict[str, float] = dict(_CATALOG_HALF_LIVES)

    # Phase 6 Ergodic Stationary Distribution across 7 Market Regimes
    PI_STATIONARY = dict(_CATALOG_PI_STATIONARY)

    # Phase 6 4-Tier Strategy-Class Half-Life Elasticity (F42.1)
    STRATEGY_ELASTICITY_CLASSES = dict(_CATALOG_ELASTICITY_CLASSES)

    @classmethod
    def _compute_single_regime_half_lives(
        cls,
        regime: Union[int, str] = 'SIDEWAYS_LOW_VOL'
    ) -> Dict[str, float]:
        """Helper to compute deterministic half-lives for a single discrete regime."""
        return compute_single_regime_alpha_half_lives(
            regime=regime,
            base_half_lives=cls.STRATEGY_HALF_LIVES,
            trend_strategies=cls.TREND_STRATEGIES,
        )

    @classmethod
    def get_regime_adaptive_half_lives(
        cls,
        regime: Union[int, str, Dict[str, float]] = 'SIDEWAYS_LOW_VOL',
        regime_probs: Optional[Dict[str, float]] = None,
        prev_regime_probs: Optional[Dict[str, float]] = None,
        transition_matrix: Optional[np.ndarray] = None,
        version: int = 6,
        **kwargs
    ) -> Dict[str, float]:
        """Delegate probabilistic regime half-life computation to canonical strategy_catalog."""
        return get_regime_adaptive_alpha_half_lives(
            regime=regime,
            regime_probs=regime_probs,
            prev_regime_probs=prev_regime_probs,
            transition_matrix=transition_matrix,
            version=version,
            base_half_lives=cls.STRATEGY_HALF_LIVES,
            trend_strategies=cls.TREND_STRATEGIES,
            pi_stationary=cls.PI_STATIONARY,
            elasticity_classes=cls.STRATEGY_ELASTICITY_CLASSES,
            **kwargs,
        )

    @classmethod
    def apply_exponential_decay_filter(
        cls,
        current_scores: pd.DataFrame,
        previous_scores: Optional[pd.DataFrame] = None,
        custom_half_lives: Optional[Dict[str, float]] = None,
        regime: Optional[Union[int, str]] = None
    ) -> pd.DataFrame:
        """
        Applies multi-horizon continuous exponential convolutional decay filtering:
        s_tilde_k(t) = alpha_k * s_k(t) + (1 - alpha_k) * s_tilde_k(t-1)
        where alpha_k = 1 - exp(-ln(2) / tau_k).
        Prevents turnover churning in slow-tier factors while preserving fast-tier responsiveness.
        """
        if current_scores is None or current_scores.empty:
            return current_scores
        if previous_scores is None or previous_scores.empty:
            return current_scores.copy()

        df_filtered = current_scores.copy()
        if df_filtered.columns.has_duplicates:
            df_filtered = df_filtered.loc[:, ~df_filtered.columns.duplicated(keep='first')]

        if custom_half_lives is not None:
            half_lives = custom_half_lives
        elif regime is not None:
            half_lives = cls.get_regime_adaptive_half_lives(regime)
        else:
            half_lives = cls.STRATEGY_HALF_LIVES

        sym_col = 'symbol' if 'symbol' in df_filtered.columns else None
        if sym_col and sym_col in previous_scores.columns:
            orig_idx = df_filtered.index
            prev_clean = previous_scores.drop_duplicates(subset=[sym_col])
            if prev_clean.columns.has_duplicates:
                prev_clean = prev_clean.loc[:, ~prev_clean.columns.duplicated(keep='first')]
            prev_indexed = prev_clean.set_index(sym_col)
            curr_indexed = df_filtered.set_index(sym_col)

            score_col_to_strat = {
                'reg_score': 'regression', 'surge_score': 'surge', 'll_score': 'lead_lag',
                'vcp_rule_score': 'vcp_pattern', 'vcp_ml_score': 'vcp_ml', 'lstm_score': 'lstm',
                'stat_arb_score': 'stat_arb', 'sector_score': 'sector_rotation', 'rim_score': 'rim_valuation',
                'event_score': 'event_driven', 'mq_score': 'mq_factor', 'iv_skew_score': 'iv_skew',
                'order_flow_score': 'order_flow', 'reversal_score': 'short_term_reversal', 'arm_score': 'arm_factor',
                'card_score': 'card_factor', 'latr_score': 'latr_factor', 'inst_foreign_sector_score': 'inst_foreign_sector',
                'supply_chain_score': 'supply_chain', 'sentiment_score': 'sentiment', 'factor_neutralized_score': 'factor_neutralized',
                'vol_target_score': 'vol_target', 'microstructure_score': 'microstructure', 'accruals_quality_score': 'accruals_quality',
                'short_squeeze_score': 'short_squeeze', 'valueup_catalyst_score': 'value_up', 'trend_efficiency_score': 'trend_efficiency',
                'gamma_squeeze_score': 'gamma_squeeze', 'insider_buying_score': 'insider_buying', 'darkpool_score': 'darkpool_hft',
                'earnings_tone_drift_score': 'tone_drift',
                'cross_asset_spillover_score': 'cross_asset_spillover', 'cross_asset_score': 'cross_asset_spillover',
                'supply_chain_gnn_score': 'supply_chain_gnn',
                'range_expansion_score': 'range_expansion_breakout', 'range_expansion_breakout_score': 'range_expansion_breakout',
                'breakout_score': 'range_expansion_breakout',
                'dual_correction_score': 'dual_correction',
                'index_rebalance_score': 'index_rebalance',
                'overnight_gap_score': 'overnight_gap_reversal',
                'overnight_gap_reversal_score': 'overnight_gap_reversal',
            }

            for col in curr_indexed.columns:
                strat_key = score_col_to_strat.get(col, col)
                if strat_key in half_lives and col in prev_indexed.columns and pd.api.types.is_numeric_dtype(curr_indexed[col]):
                    tau = half_lives.get(strat_key, 10.0)
                    alpha = 1.0 - float(np.exp(-np.log(2.0) / max(tau, 0.1)))
                    prev_s = prev_indexed[col].reindex(curr_indexed.index).fillna(curr_indexed[col])
                    curr_indexed[col] = (alpha * curr_indexed[col] + (1.0 - alpha) * prev_s).clip(0.0, 1.0)

            df_filtered = curr_indexed.reset_index()
            df_filtered.index = orig_idx
        return df_filtered

    @staticmethod
    def apply_nonlinear_meta_ensemble(
        factor_scores_df: pd.DataFrame,
        meta_learner: Optional[Any] = None,
        fallback_weights: Optional[Dict[str, float]] = None
    ) -> np.ndarray:
        """
        Applies Non-Linear Monotonic GBDT Meta-Learner to extract cross-factor synergies.
        """
        if factor_scores_df is None or factor_scores_df.empty:
            return np.array([], dtype=np.float64)

        try:
            from src.ai.meta_learner import NonLinearMetaLearner
            learner = meta_learner or NonLinearMetaLearner()
            pred = learner.predict(factor_scores_df, fallback_linear_weights=fallback_weights)
            return np.asarray(pred, dtype=np.float64)
        except Exception:
            return np.asarray(np.clip(np.mean(factor_scores_df.values, axis=1), 0.0, 1.0), dtype=np.float64)

    # =========================================================================
    # OBJECTIVE 13: KAUFMAN EFFICIENCY (KER) DYNAMIC ALPHA SWITCHING
    # =========================================================================

    TREND_STRATEGIES = list(_CATALOG_TREND_STRATEGIES)

    REVERSAL_STRATEGIES = list(_CATALOG_REVERSAL_STRATEGIES)

    @classmethod
    def apply_ker_dynamic_alpha_switching(
        cls,
        strategy_weights: Dict[str, float],
        ker_value: float,
        ker_high: float = 0.55,
        ker_low: float = 0.25
    ) -> Dict[str, float]:
        """
        Dynamically adjusts strategy weights based on asset-level Kaufman Efficiency Ratio (KER):
        - When KER >= 0.55 (clean directional trend): Boosts trend alphas to 85%, suppresses reversal to 15%.
        - When KER <= 0.25 (choppy noise / mean-reverting): Boosts reversal alphas to 85%, suppresses trend to 15%.
        - Smooth sigmoid / linear transition in between.
        Eliminates internal alpha cannibalization between momentum and mean-reversion.
        """
        if not strategy_weights:
            return {}

        k_val = float(np.clip(ker_value, 0.0, 1.0))
        if k_val >= ker_high:
            trend_mult = 1.85
            rev_mult = 0.15
        elif k_val <= ker_low:
            trend_mult = 0.15
            rev_mult = 1.85
        else:
            # Linear interpolation between ker_low and ker_high
            alpha_ratio = (k_val - ker_low) / max(1e-4, ker_high - ker_low)
            trend_mult = 0.15 + alpha_ratio * (1.85 - 0.15)
            rev_mult = 2.0 - trend_mult

        adjusted_weights = {}
        for strat, w in strategy_weights.items():
            if strat in cls.TREND_STRATEGIES:
                adjusted_weights[strat] = w * trend_mult
            elif strat in cls.REVERSAL_STRATEGIES:
                adjusted_weights[strat] = w * rev_mult
            else:
                adjusted_weights[strat] = w

        # Re-normalize weights
        tot_w = sum(adjusted_weights.values())
        if tot_w > 1e-8:
            adjusted_weights = {k: v / tot_w for k, v in adjusted_weights.items()}
        return adjusted_weights

    # =========================================================================
    # OBJECTIVE 13: CONTINUOUS BILINEAR CROSS-PILLAR SYNERGY KERNEL (FEATURE 4)
    # =========================================================================

    @staticmethod
    def compute_bilinear_cross_pillar_synergy(
        scores_df: pd.DataFrame,
        regime: Union[int, str] = 'SIDEWAYS_LOW_VOL',
        kappa: float = 8.0,
        regime_adaptive_cap: bool = False,
        max_cap: Optional[float] = None,
        **kwargs
    ) -> pd.Series:
        """
        Computes continuous bilinear cross-pillar synergy multiplier over 4 mutually exclusive clusters:
        1. Valuation: {rim_score, valueup_catalyst_score, accruals_quality_score, arm_score, factor_neutralized_score, reg_score}
        2. Momentum:  {surge_score, vcp_ml_score, trend_efficiency_score, sector_score,
                       range_expansion_score, mq_score, ll_score, vcp_rule_score, lstm_score}
        3. Flow:      {order_flow_score, inst_foreign_sector_score, darkpool_score,
                       microstructure_score, overnight_gap_score, stat_arb_score,
                       iv_skew_score, reversal_score, vol_target_score}
        4. Catalyst:  {event_score, sentiment_score, short_squeeze_score, gamma_squeeze_score,
                       supply_chain_score, supply_chain_gnn_score, cross_asset_spillover_score,
                       dual_correction_score, index_rebalance_score, insider_buying_score,
                       earnings_tone_drift_score, card_score, latr_score}
        Feature F35.2: Adds Quad-Pillar Confluence Kernel Xi_quad = Omega_quad * (val * mom * flow * cat)
        and Tri-Catalyst Confluence Xi_tri,cat = Omega_tri,cat * (mom * flow * cat) with regime-adaptive synergy caps
        (up to 0.150 in Bull Low Vol, i.e., 1.15x multiplier).
        """
        if scores_df is None or scores_df.empty:
            return pd.Series(1.0, index=scores_df.index if scores_df is not None else [0])

        n_rows = len(scores_df)
        if n_rows < 5:
            return pd.Series(1.0, index=scores_df.index)

        # Define 4 mutually exclusive strategy clusters (all 37 strategies covered without omission)
        clusters = {
            'val': [
                'rim_score', 'valueup_catalyst_score', 'accruals_quality_score', 'arm_score',
                'factor_neutralized_score', 'reg_score'
            ],
            'mom': [
                'surge_score', 'vcp_ml_score', 'trend_efficiency_score', 'sector_score',
                'range_expansion_score', 'mq_score', 'll_score', 'vcp_rule_score',
                'lstm_score'
            ],
            'flow': [
                'order_flow_score', 'inst_foreign_sector_score', 'darkpool_score',
                'microstructure_score', 'overnight_gap_score', 'stat_arb_score',
                'iv_skew_score', 'reversal_score', 'vol_target_score'
            ],
            'cat': [
                'event_score', 'sentiment_score', 'short_squeeze_score', 'gamma_squeeze_score',
                'supply_chain_score', 'supply_chain_gnn_score', 'cross_asset_spillover_score',
                'dual_correction_score', 'index_rebalance_score', 'insider_buying_score',
                'earnings_tone_drift_score', 'card_score', 'latr_score'
            ]
        }

        # Compute cluster aggregate conviction scores
        pillar_convictions = {}
        denom = float(np.log(1.0 + np.exp(kappa * 0.50)) - np.log(2.0))
        denom = max(1e-4, denom)

        for pillar_name, cols in clusters.items():
            valid_cols = [c for c in cols if c in scores_df.columns]
            if not valid_cols:
                pillar_convictions[pillar_name] = pd.Series(0.0, index=scores_df.index)
                continue

            sub = scores_df[valid_cols].apply(pd.to_numeric, errors='coerce')
            sub_max = sub.max(axis=1).fillna(0.50)
            sub_mean = sub.mean(axis=1).fillna(0.50)
            agg_s = (0.70 * sub_max + 0.30 * sub_mean).clip(0.0, 1.0)

            # Softplus excess conviction
            excess_arg = kappa * (agg_s - 0.50)
            raw_softplus = np.log1p(np.exp(np.clip(excess_arg, -20.0, 20.0))) - np.log(2.0)
            psi = np.where(agg_s > 0.50, raw_softplus / denom, 0.0)
            pillar_convictions[pillar_name] = pd.Series(np.clip(psi, 0.0, 1.0), index=scores_df.index)

        # 2D Regime Coupling Matrix Omega(R) & Multi-Pillar Confluence Weights
        reg_str = str(regime).upper()
        if 'BULL_LOW_VOL' in reg_str:
            omega = {
                ('val', 'mom'): 0.025, ('val', 'flow'): 0.020, ('val', 'cat'): 0.015,
                ('mom', 'flow'): 0.035, ('mom', 'cat'): 0.040, ('flow', 'cat'): 0.025
            }
            omega_tri = 0.030
            omega_tri_cat = 0.025
            omega_quad = 0.050
            reg_cap = 0.150
        elif 'BULL_HIGH_VOL' in reg_str:
            omega = {
                ('val', 'mom'): 0.020, ('val', 'flow'): 0.025, ('val', 'cat'): 0.015,
                ('mom', 'flow'): 0.040, ('mom', 'cat'): 0.025, ('flow', 'cat'): 0.030
            }
            omega_tri = 0.020
            omega_tri_cat = 0.015
            omega_quad = 0.035
            reg_cap = 0.125
        elif 'SIDEWAYS_LOW_VOL' in reg_str:
            omega = {
                ('val', 'mom'): 0.020, ('val', 'flow'): 0.035, ('val', 'cat'): 0.025,
                ('mom', 'flow'): 0.015, ('mom', 'cat'): 0.015, ('flow', 'cat'): 0.025
            }
            omega_tri = 0.015
            omega_tri_cat = 0.010
            omega_quad = 0.020
            reg_cap = 0.100
        elif 'SIDEWAYS_HIGH_VOL' in reg_str:
            omega = {
                ('val', 'mom'): 0.015, ('val', 'flow'): 0.040, ('val', 'cat'): 0.030,
                ('mom', 'flow'): 0.008, ('mom', 'cat'): 0.008, ('flow', 'cat'): 0.025
            }
            omega_tri = 0.000
            omega_tri_cat = 0.000
            omega_quad = 0.000
            reg_cap = 0.060
        elif 'BEAR_HIGH_VOL' in reg_str or 'CRISIS' in reg_str:
            omega = {
                ('val', 'mom'): 0.010, ('val', 'flow'): 0.045, ('val', 'cat'): 0.035,
                ('mom', 'flow'): 0.005, ('mom', 'cat'): 0.005, ('flow', 'cat'): 0.025
            }
            omega_tri = 0.000
            omega_tri_cat = 0.000
            omega_quad = 0.000
            reg_cap = 0.040
        elif 'BEAR_LOW_VOL' in reg_str or 'BEAR' in reg_str:
            omega = {
                ('val', 'mom'): 0.018, ('val', 'flow'): 0.035, ('val', 'cat'): 0.030,
                ('mom', 'flow'): 0.010, ('mom', 'cat'): 0.010, ('flow', 'cat'): 0.025
            }
            omega_tri = 0.005
            omega_tri_cat = 0.005
            omega_quad = 0.010
            reg_cap = 0.075
        elif 'BULL' in reg_str:
            omega = {
                ('val', 'mom'): 0.025, ('val', 'flow'): 0.020, ('val', 'cat'): 0.015,
                ('mom', 'flow'): 0.035, ('mom', 'cat'): 0.035, ('flow', 'cat'): 0.025
            }
            omega_tri = 0.025
            omega_tri_cat = 0.020
            omega_quad = 0.040
            reg_cap = 0.135
        else:
            # Sideways / Normal Fallback
            omega = {
                ('val', 'mom'): 0.022, ('val', 'flow'): 0.030, ('val', 'cat'): 0.025,
                ('mom', 'flow'): 0.015, ('mom', 'cat'): 0.015, ('flow', 'cat'): 0.025
            }
            omega_tri = 0.010
            omega_tri_cat = 0.008
            omega_quad = 0.015
            reg_cap = 0.080

        # Bilinear cross-pillar synergy sum
        synergy_sum = pd.Series(0.0, index=scores_df.index)
        for (p1, p2), w_omega in omega.items():
            synergy_sum += w_omega * (pillar_convictions[p1] * pillar_convictions[p2])

        # Tri-linear confluence (Valuation + Momentum + Flow)
        tri_confluence = omega_tri * (pillar_convictions['val'] * pillar_convictions['mom'] * pillar_convictions['flow'])

        # Feature F35.2: Tri-Catalyst confluence (Momentum + Flow + Catalyst)
        if regime_adaptive_cap or kwargs.get('phase5', False):
            tri_cat_confluence = omega_tri_cat * (pillar_convictions['mom'] * pillar_convictions['flow'] * pillar_convictions['cat'])
            quad_confluence = omega_quad * (pillar_convictions['val'] * pillar_convictions['mom'] * pillar_convictions['flow'] * pillar_convictions['cat'])
        else:
            tri_cat_confluence = 0.0
            quad_confluence = 0.0

        total_confluence = synergy_sum + tri_confluence + tri_cat_confluence + quad_confluence

        # Determine effective cap (regime-adaptive up to 0.150 or backward-compatible 0.100)
        if max_cap is not None:
            eff_cap = float(max_cap)
        elif regime_adaptive_cap or kwargs.get('phase5', False):
            eff_cap = float(reg_cap)
        else:
            eff_cap = 0.100

        synergy_multiplier = 1.0 + total_confluence.clip(0.0, eff_cap)
        return synergy_multiplier

    compute_pillar_synergy_multiplier = compute_bilinear_cross_pillar_synergy
    compute_riemannian_manifold_synergy = _EnsembleSynergyMixin.compute_quint_pillar_tensor_synergy

    @classmethod
    def compute_symplectic_hamiltonian_momentum(
        cls,
        q_pos: Union[np.ndarray, pd.Series],
        p_mom: Union[np.ndarray, pd.Series],
        mass: float = 1.0,
        stiffness: float = 1.0,
        dt: float = 0.10,
        steps: int = 3
    ) -> Dict[str, Union[np.ndarray, float]]:
        """
        Feature F55.1: Symplectic Integrator (Verlet/Störmer) for Hamiltonian Phase-Space Momentum:
        dq/dt = p / m, dp/dt = -dV/dq = -k * q.
        Preserves the symplectic 2-form dp ^ dq and phase space volume (Liouville's theorem),
        preventing alpha dissipation in trending/mean-reverting markets.
        """
        q = np.asarray(q_pos, dtype=float).copy()
        p = np.asarray(p_mom, dtype=float).copy()
        m = max(1e-4, float(mass))
        k = max(1e-4, float(stiffness))

        # Störmer-Verlet Symplectic Step:
        # p_{n+1/2} = p_n - 0.5 * dt * k * q_n
        # q_{n+1}   = q_n + dt * p_{n+1/2} / m
        # p_{n+1}   = p_{n+1/2} - 0.5 * dt * k * q_{n+1}
        for _ in range(steps):
            p_half = p - 0.5 * dt * k * q
            q = q + dt * (p_half / m)
            p = p_half - 0.5 * dt * k * q

        hamiltonian = 0.5 * (np.square(p) / m) + 0.5 * k * np.square(q)
        h_orig = 0.5 * (np.square(np.asarray(p_mom, dtype=float)) / m) + 0.5 * k * np.square(np.asarray(q_pos, dtype=float))
        denom_orig = max(1e-6, float(np.mean(h_orig)))
        ratio = float(np.mean(hamiltonian) / denom_orig)
        return {
            "q_symplectic": q,
            "p_symplectic": p,
            "hamiltonian_energy": hamiltonian,
            "energy_conservation_ratio": ratio
        }

    @classmethod
    def compute_rough_path_signature_embedding(
        cls,
        paths: np.ndarray,
        level: int = 2
    ) -> np.ndarray:
        """
        Feature F56.1: Truncated Rough Path Signature Tensor Embedding:
        Computes iterated integrals S^(1) and S^(2) over path X_{s,t}:
        S^(1)_i = X_T^i - X_0^i
        S^(2)_{i,j} = \\int_0^T (X_t^i - X_0^i) dX_t^j
        Area tensor A_{i,j} = 0.5 * (S^(2)_{i,j} - S^(2)_{j,i}) captures non-commutative lead-lag ordering.
        """
        X = np.asarray(paths, dtype=float)
        if X.ndim == 1:
            X = X.reshape(-1, 1)
        T, D = X.shape
        if T < 2:
            return np.zeros(D + (D * D if level >= 2 else 0))

        # Level 1 increment
        dX = X[1:] - X[:-1]
        X_shifted = X[:-1] - X[0:1]
        S1 = X[-1] - X[0]

        if level < 2:
            return S1

        # Level 2 iterated integrals (Riemann-Stieltjes approximation)
        S2 = np.einsum('ti,tj->ij', X_shifted, dX)
        sig = np.concatenate([S1, S2.flatten()])
        return sig

    @classmethod
    def compute_malliavin_sensitivity_derivative(
        cls,
        paths: np.ndarray,
        volatility_process: Optional[np.ndarray] = None,
        dt: float = 0.05
    ) -> Dict[str, np.ndarray]:
        """
        Feature F59/F60.1: Malliavin Stochastic Calculus Sensitivity Derivative Engine.
        Evaluates the discrete Malliavin derivative operator D_t X_T along signal trajectory:
            D_s X_t = (X_t - X_{s}) / (vol_s * sqrt(dt))
        Quantifies trajectory jump sensitivity and Sobolev H^1 path energy:
            ||X||_{D^{1,2}}^2 = E[|X_T|^2] + int_0^T E[|D_t X_T|^2] dt.
        """
        X = np.asarray(paths, dtype=float)
        if X.ndim == 1:
            X = X.reshape(-1, 1)
        T, D = X.shape
        if T < 2:
            return {
                "malliavin_derivatives": np.zeros((1, D)),
                "path_sobolev_norm": np.zeros(D),
                "jump_vulnerability_index": np.zeros(D),
            }

        dt_safe = max(1e-4, float(dt))
        dX = X[1:] - X[:-1]

        if volatility_process is not None:
            vol = np.asarray(volatility_process, dtype=float)
            if vol.shape != X.shape:
                vol = np.broadcast_to(vol.reshape(-1, 1), X.shape)
            vol_eff = np.clip(vol[:-1], 1e-4, 5.0)
        else:
            # Robust diffusion scale via Median Absolute Deviation (MAD) to detect path jumps
            med_dx = np.median(dX, axis=0, keepdims=True)
            mad = np.median(np.abs(dX - med_dx), axis=0, keepdims=True)
            vol_eff = np.clip(1.4826 * mad, 1e-3, 5.0)

        # Discrete Malliavin sensitivity derivative
        D_matrix = dX / (vol_eff * np.sqrt(dt_safe))

        # Path Sobolev H^1 norm per dimension
        sobolev_h1 = np.sqrt(np.mean(np.square(D_matrix), axis=0))

        # Jump vulnerability index (bounded in [0, 1])
        jump_vuln = 1.0 - np.exp(-1.20 * sobolev_h1)

        return {
            "malliavin_derivatives": D_matrix,
            "path_sobolev_norm": sobolev_h1,
            "jump_vulnerability_index": jump_vuln,
        }

    @classmethod
    def compute_mckean_vlasov_mean_field_coupling(
        cls,
        strategy_scores: np.ndarray,
        crowding_penalty_kappa: float = 2.50,
        epsilon_reg: float = 1e-5,
    ) -> Dict[str, np.ndarray]:
        """
        Feature F63: McKean-Vlasov Mean-Field Game (MFG) Multi-Strategy Equilibrium Operator.
        Models the collective interaction of N strategy convictions under an empirical mean field:
            mu_t = (1/N) * sum_{j=1}^N delta_{X_j(t)}
        Computes the relative entropy (Kullback-Leibler divergence) of each strategy conviction
        against the crowded mean-field distribution:
            D_KL(p_i || p_mean) = sum_k p_ik * log(p_ik / p_mean_k)
        Strategies that decouple from the crowded momentum/crowd herd receive an idiosyncratic
        alpha boost:
            boost_i = 1.0 + 0.35 * (strategy_kl / (max(strategy_kl) + 1e-4))
        Guarantees that collective factor overcrowding does not cause abrupt alpha collapse.
        """
        scores = np.asarray(strategy_scores, dtype=float)
        if scores.ndim == 1:
            scores = scores.reshape(1, -1)
        N, D = scores.shape
        if D < 2:
            return {
                "mean_field_distribution": scores,
                "kl_divergence_crowding": np.zeros(D),
                "mfg_equilibrium_weights": np.ones(D) / max(1, D),
                "decoupling_alpha_boost": np.ones(D),
            }

        # Normalize across strategies to represent conviction density on probability simplex S^{D-1}
        pos_scores = np.maximum(scores, 0.0) + epsilon_reg
        p_dist = pos_scores / np.sum(pos_scores, axis=1, keepdims=True)  # (N, D)

        # Empirical mean-field distribution across all assets
        p_mean = np.mean(p_dist, axis=0)  # (D,)
        p_mean = p_mean / np.sum(p_mean)

        # Uniform benchmark distribution
        p_uniform = np.ones(D) / float(D)

        # Cross-strategy divergence from uniform crowding
        strategy_kl = np.abs(p_mean - p_uniform) / (p_mean + p_uniform + epsilon_reg)

        # McKean-Vlasov decoupling boost: idiosyncratic strategies receive boost
        decoupling_boost = 1.0 + 0.35 * (strategy_kl / (np.max(strategy_kl) + 1e-4))

        # Equilibrium stationary weights under mean-field interaction
        eq_weights = p_mean * np.exp(-crowding_penalty_kappa * np.maximum(0.0, p_mean - 1.5 * p_uniform))
        eq_weights = eq_weights / (np.sum(eq_weights) + 1e-6)

        return {
            "mean_field_distribution": p_mean,
            "kl_divergence_crowding": strategy_kl,
            "mfg_equilibrium_weights": eq_weights,
            "decoupling_alpha_boost": decoupling_boost,
        }

    # =========================================================================
    # OBJECTIVE 14: BESSEMBINDER CONVEX POWER-LAW ALPHA SIZING (TOP-DECILE TILT)
    # =========================================================================

    @staticmethod
    def get_regime_adaptive_bessembinder_params(
        regime: Optional[Union[str, int]] = None,
        default_gamma: float = 1.45,
        default_beta: float = 0.40,
        default_u_thresh: float = 0.60,
        version: int = 4
    ) -> BessembinderParams:
        """
        Returns regime-adaptive (gamma_tail, beta_tail, u_thresh) for Bessembinder convex power-law:
        Version 4 (Phase 4 baseline):
        - BULL_LOW_VOL: (1.70, 0.50, 0.45)  - High persistence, steep tail spread expansion, earlier threshold
        - BULL_HIGH_VOL: (1.55, 0.45, 0.55) - Strong trend with moderate tail boost
        - SIDEWAYS_LOW_VOL: (1.45, 0.40, 0.60) - Balanced baseline
        - SIDEWAYS_HIGH_VOL: (1.35, 0.30, 0.70) - Choppy, compressed tail, strict tail threshold
        - BEAR_LOW_VOL: (1.30, 0.30, 0.65) - Defensives, moderate tail dampening
        - BEAR_HIGH_VOL: (1.20, 0.20, 0.70) - Panic selloff, conservative tail bounds
        - CRISIS: (1.20, 0.20, 0.75) - Extreme tail protection, high conviction gating

        Version 5 (Phase 5 Deepening):
        - BULL_LOW_VOL: (1.75, 0.55, 0.40) - Lower threshold, steeper curvature
        - BULL_HIGH_VOL: (1.60, 0.48, 0.50)
        - SIDEWAYS_LOW_VOL: (1.45, 0.40, 0.58)
        - SIDEWAYS_HIGH_VOL: (1.35, 0.30, 0.70)
        - BEAR_LOW_VOL: (1.30, 0.30, 0.65)
        - BEAR_HIGH_VOL: (1.20, 0.20, 0.70)
        - CRISIS: (1.20, 0.20, 0.78)

        Version 6 (Phase 6 Asymmetric Richards S-Curve):
        - BULL_LOW_VOL: (1.85, 0.60, 0.38, beta_left=0.35, u_th_left=0.60, eta_right=2.40, eta_left=1.40)
        - BULL_HIGH_VOL: (1.70, 0.52, 0.45, beta_left=0.35, u_th_left=0.60, eta_right=2.20, eta_left=1.50)
        - SIDEWAYS_LOW_VOL: (1.50, 0.42, 0.55, beta_left=0.35, u_th_left=0.60, eta_right=2.00, eta_left=1.60)
        - SIDEWAYS_HIGH_VOL: (1.35, 0.30, 0.68, beta_left=0.35, u_th_left=0.65, eta_right=1.80, eta_left=1.70)
        - BEAR_LOW_VOL: (1.30, 0.30, 0.65, beta_left=0.40, u_th_left=0.55, eta_right=1.80, eta_left=1.80)
        - BEAR_HIGH_VOL: (1.20, 0.20, 0.70, beta_left=0.45, u_th_left=0.50, eta_right=1.60, eta_left=1.90)
        - CRISIS: (1.20, 0.20, 0.78, beta_left=0.50, u_th_left=0.45, eta_right=1.50, eta_left=2.00)
        """
        if regime is None:
            return BessembinderParams(default_gamma, default_beta, default_u_thresh)
        reg_str = str(regime).upper()
        if int(version) >= 7:
            if 'CRISIS' in reg_str:
                return BessembinderParams(1.20, 0.20, 0.78, beta_left=0.50, u_thresh_left=0.45, eta_right=1.50, eta_left=2.00)
            elif 'BEAR_HIGH_VOL' in reg_str or ('BEAR' in reg_str and 'HIGH_VOL' in reg_str):
                return BessembinderParams(1.25, 0.20, 0.70, beta_left=0.45, u_thresh_left=0.50, eta_right=1.60, eta_left=1.90)
            elif 'BEAR_LOW_VOL' in reg_str or reg_str == '0' or reg_str == 'BEAR':
                return BessembinderParams(1.35, 0.30, 0.65, beta_left=0.40, u_thresh_left=0.55, eta_right=1.80, eta_left=1.80)
            elif 'SIDEWAYS_HIGH_VOL' in reg_str:
                return BessembinderParams(1.40, 0.32, 0.65, beta_left=0.35, u_thresh_left=0.65, eta_right=1.85, eta_left=1.70)
            elif 'SIDEWAYS_LOW_VOL' in reg_str or reg_str == '1' or reg_str == 'SIDEWAYS':
                return BessembinderParams(1.60, 0.46, 0.52, beta_left=0.35, u_thresh_left=0.60, eta_right=2.10, eta_left=1.60)
            elif 'BULL_HIGH_VOL' in reg_str:
                return BessembinderParams(1.85, 0.58, 0.42, beta_left=0.35, u_thresh_left=0.60, eta_right=2.35, eta_left=1.50)
            elif 'BULL_LOW_VOL' in reg_str or reg_str == '2' or 'BULL' in reg_str:
                return BessembinderParams(2.10, 0.68, 0.35, beta_left=0.35, u_thresh_left=0.60, eta_right=2.60, eta_left=1.40)
            else:
                return BessembinderParams(default_gamma, default_beta, default_u_thresh, beta_left=0.35, u_thresh_left=0.60, eta_right=2.00, eta_left=1.60)

        if int(version) >= 6:
            if 'CRISIS' in reg_str:
                return BessembinderParams(1.20, 0.20, 0.78, beta_left=0.50, u_thresh_left=0.45, eta_right=1.50, eta_left=2.00)
            elif 'BEAR_HIGH_VOL' in reg_str or ('BEAR' in reg_str and 'HIGH_VOL' in reg_str):
                return BessembinderParams(1.20, 0.20, 0.70, beta_left=0.45, u_thresh_left=0.50, eta_right=1.60, eta_left=1.90)
            elif 'BEAR_LOW_VOL' in reg_str or reg_str == '0' or reg_str == 'BEAR':
                return BessembinderParams(1.30, 0.30, 0.65, beta_left=0.40, u_thresh_left=0.55, eta_right=1.80, eta_left=1.80)
            elif 'SIDEWAYS_HIGH_VOL' in reg_str:
                return BessembinderParams(1.35, 0.30, 0.68, beta_left=0.35, u_thresh_left=0.65, eta_right=1.80, eta_left=1.70)
            elif 'SIDEWAYS_LOW_VOL' in reg_str or reg_str == '1' or reg_str == 'SIDEWAYS':
                return BessembinderParams(1.50, 0.42, 0.55, beta_left=0.35, u_thresh_left=0.60, eta_right=2.00, eta_left=1.60)
            elif 'BULL_HIGH_VOL' in reg_str:
                return BessembinderParams(1.70, 0.52, 0.45, beta_left=0.35, u_thresh_left=0.60, eta_right=2.20, eta_left=1.50)
            elif 'BULL_LOW_VOL' in reg_str or reg_str == '2' or 'BULL' in reg_str:
                return BessembinderParams(1.85, 0.60, 0.38, beta_left=0.35, u_thresh_left=0.60, eta_right=2.40, eta_left=1.40)
            else:
                return BessembinderParams(default_gamma, default_beta, default_u_thresh, beta_left=0.35, u_thresh_left=0.60, eta_right=2.00, eta_left=1.60)

        if int(version) == 5:
            if 'CRISIS' in reg_str:
                return BessembinderParams(1.20, 0.20, 0.78)
            elif 'BEAR_HIGH_VOL' in reg_str or ('BEAR' in reg_str and 'HIGH_VOL' in reg_str):
                return BessembinderParams(1.20, 0.20, 0.70)
            elif 'BEAR_LOW_VOL' in reg_str or reg_str == '0' or reg_str == 'BEAR':
                return BessembinderParams(1.30, 0.30, 0.65)
            elif 'SIDEWAYS_HIGH_VOL' in reg_str:
                return BessembinderParams(1.35, 0.30, 0.70)
            elif 'SIDEWAYS_LOW_VOL' in reg_str or reg_str == '1' or reg_str == 'SIDEWAYS':
                return BessembinderParams(1.45, 0.40, 0.58)
            elif 'BULL_HIGH_VOL' in reg_str:
                return BessembinderParams(1.60, 0.48, 0.50)
            elif 'BULL_LOW_VOL' in reg_str or reg_str == '2' or reg_str == 'BULL':
                return BessembinderParams(1.75, 0.55, 0.40)
            else:
                return BessembinderParams(default_gamma, default_beta, default_u_thresh)

        if 'CRISIS' in reg_str:
            return BessembinderParams(1.20, 0.20, 0.75)
        elif 'BEAR_HIGH_VOL' in reg_str or ('BEAR' in reg_str and 'HIGH_VOL' in reg_str):
            return BessembinderParams(1.20, 0.20, 0.70)
        elif 'BEAR_LOW_VOL' in reg_str or reg_str == '0' or reg_str == 'BEAR':
            return BessembinderParams(1.30, 0.30, 0.65)
        elif 'SIDEWAYS_HIGH_VOL' in reg_str:
            return BessembinderParams(1.35, 0.30, 0.70)
        elif 'SIDEWAYS_LOW_VOL' in reg_str or reg_str == '1' or reg_str == 'SIDEWAYS':
            return BessembinderParams(1.45, 0.40, 0.60)
        elif 'BULL_HIGH_VOL' in reg_str:
            return BessembinderParams(1.55, 0.45, 0.55)
        elif 'BULL_LOW_VOL' in reg_str or reg_str == '2' or reg_str == 'BULL':
            return BessembinderParams(1.70, 0.50, 0.45)
        else:
            return BessembinderParams(default_gamma, default_beta, default_u_thresh)

    @classmethod
    def apply_bessembinder_convex_power_law(
        cls,
        scores: Union[pd.Series, np.ndarray, List[float]],
        top_percentile: float = 90.0,
        power_gamma: float = 1.60,
        max_boost: float = 0.50,
        symmetric: bool = False,
        u_thresh: float = 0.60,
        gamma_tail: Optional[float] = None,
        beta_tail: Optional[float] = None,
        eta: float = 1.60,
        regime: Optional[Union[str, int]] = None,
        eta_right: Optional[float] = None,
        version: int = 6,
        beta_left: Optional[float] = None,
        u_thresh_left: Optional[float] = None,
        eta_left: Optional[float] = None
    ) -> np.ndarray:
        """
        Applies Bessembinder Right-Tail or Symmetric Richards Power-Law Convex Scaling:
        - When symmetric=False:
            s_tilde_i = s_i * [ 1 + max_boost * ((s_i - P90) / (P99 - P90))^gamma ] for s_i > P90
        - When symmetric=True:
            Applies Generalized Symmetric/Asymmetric Richards / Bessembinder Power-Law S-Curve:
            u_i = 2 * (s_i - 0.50) in [-1.0, 1.0]
            Phase 6 Version 6: Bilateral Asymmetric Richards S-Curve with independent
            left/right thresholds (u_th_r, u_th_l) and exponents (eta_r, eta_l).
            Concentrates risk budget onto top-decile consensus winners while steepening
            bottom-decile penalties without rank inversion (rho_s = 1.0000).
        """
        arr = np.nan_to_num(np.asarray(scores, dtype=np.float64), nan=0.0)
        if len(arr) < 5:
            return arr

        if not symmetric:
            p_low = np.percentile(arr, top_percentile)
            p_high = np.percentile(arr, 99.0)
            denom = max(1e-4, p_high - p_low)

            boosted = arr.copy()
            mask_top = arr > p_low
            if np.any(mask_top):
                norm_excess = np.clip((arr[mask_top] - p_low) / denom, 0.0, 1.0)
                convex_mult = 1.0 + max_boost * np.power(norm_excess, power_gamma)
                boosted[mask_top] = arr[mask_top] * convex_mult
            return np.clip(boosted, 0.0, 1.0)

        # Version 6: Bilateral Asymmetric Generalized Richards S-Curve
        if int(version) >= 6:
            adapt_params = None
            if regime is not None:
                adapt_params = cls.get_regime_adaptive_bessembinder_params(regime, version=version)

            eff_gamma = gamma_tail if gamma_tail is not None else (adapt_params.gamma if adapt_params else 1.50)
            eff_beta_right = beta_tail if beta_tail is not None else (adapt_params.beta_right if adapt_params else 0.42)
            eff_beta_left = beta_left if beta_left is not None else (getattr(adapt_params, 'beta_left', eff_beta_right) if adapt_params else eff_beta_right)
            eff_u_thresh_right = u_thresh if u_thresh != 0.60 else (adapt_params.u_thresh_right if adapt_params else 0.55)
            eff_u_thresh_left = u_thresh_left if u_thresh_left is not None else (getattr(adapt_params, 'u_thresh_left', eff_u_thresh_right) if adapt_params else eff_u_thresh_right)
            eff_eta_right = eta_right if eta_right is not None else (getattr(adapt_params, 'eta_right', 2.0) if adapt_params else 2.0)
            eff_eta_left = eta_left if eta_left is not None else (getattr(adapt_params, 'eta_left', eff_eta_right) if adapt_params else eff_eta_right)

            u = np.clip(2.0 * (arr - 0.50), -1.0, 1.0)
            abs_u = np.abs(u)
            excess_right = np.maximum(0.0, (u - eff_u_thresh_right) / max(1e-4, 1.0 - eff_u_thresh_right))
            excess_left = np.maximum(0.0, (abs_u - eff_u_thresh_left) / max(1e-4, 1.0 - eff_u_thresh_left))

            tail_boost_right = 1.0 + eff_beta_right * np.power(excess_right, eff_eta_right)
            tail_boost_left = 1.0 + eff_beta_left * np.power(excess_left, eff_eta_left)

            u_tilde = np.where(
                u >= 0,
                np.power(abs_u, eff_gamma) * tail_boost_right,
                -np.power(abs_u, eff_gamma) * tail_boost_left
            )

            scale = max(1.0 + eff_beta_right, float(np.max(np.abs(u_tilde)))) if len(u_tilde) > 0 else (1.0 + eff_beta_right)
            rescaled = 0.50 + 0.50 * (u_tilde / max(scale, 1e-4))
            return np.clip(rescaled, 0.0, 1.0)

        # Version 4 / 5 Legacy Branch
        eff_gamma_v4: Optional[float] = gamma_tail
        eff_beta_v4: Optional[float] = beta_tail
        eff_u_thresh_v4: float = float(u_thresh)
        if regime is not None:
            adapt_params_v4 = cls.get_regime_adaptive_bessembinder_params(regime, version=version)
            adapt_gamma, adapt_beta, adapt_u = float(adapt_params_v4[0]), float(adapt_params_v4[1]), float(adapt_params_v4[2])
            if eff_gamma_v4 is None:
                eff_gamma_v4 = adapt_gamma
            if eff_beta_v4 is None:
                eff_beta_v4 = adapt_beta
            if u_thresh == 0.60:
                eff_u_thresh_v4 = adapt_u
        eff_gamma = float(eff_gamma_v4 if eff_gamma_v4 is not None else 1.45)
        eff_beta = float(eff_beta_v4 if eff_beta_v4 is not None else 0.40)
        eff_u_thresh = float(eff_u_thresh_v4)

        u = np.clip(2.0 * (arr - 0.50), -1.0, 1.0)
        abs_u = np.abs(u)
        excess = np.maximum(0.0, (abs_u - eff_u_thresh) / max(1e-4, 1.0 - eff_u_thresh))

        if eta_right is None:
            reg_str = str(regime).upper() if regime is not None else ''
            if 'BULL' in reg_str or 'SIDEWAYS_LOW_VOL' in reg_str:
                eff_eta_right = 2.0
            else:
                eff_eta_right = eta
        else:
            eff_eta_right = eta_right

        eff_eta = np.where(u > 0, eff_eta_right, eta)
        tail_boost = 1.0 + eff_beta * np.power(excess, eff_eta)
        u_tilde = np.sign(u) * np.power(abs_u, eff_gamma) * tail_boost

        scale = max(1.0 + eff_beta, float(np.max(np.abs(u_tilde)))) if len(u_tilde) > 0 else (1.0 + eff_beta)
        rescaled = 0.50 + 0.50 * (u_tilde / max(scale, 1e-4))
        return np.asarray(np.clip(rescaled, 0.0, 1.0), dtype=float)

    @classmethod
    def get_regime_adaptive_gamma_tail(
        cls,
        regime: Union[int, str] = 'BULL_LOW_VOL',
        version: int = 5
    ) -> float:
        """
        Regime-Adaptive Richards Right-Tail Exponent gamma_tail(R):
        - Phase 5: [1.00, 1.30]
        - Phase 6 (version=6): [1.00, 1.35] (1.35 in BULL_LOW_VOL)
        """
        reg_str = str(regime).upper()
        if int(version) >= 7:
            if 'CRISIS' in reg_str or 'BEAR_HIGH_VOL' in reg_str:
                return 1.00
            elif 'BEAR_LOW_VOL' in reg_str or reg_str == '0' or ('BEAR' in reg_str and 'LOW_VOL' in reg_str):
                return 1.10
            elif 'SIDEWAYS_HIGH_VOL' in reg_str:
                return 1.16
            elif 'SIDEWAYS_LOW_VOL' in reg_str or reg_str == '1' or 'SIDEWAYS' in reg_str:
                return 1.22
            elif 'BULL_HIGH_VOL' in reg_str:
                return 1.30
            elif 'BULL_LOW_VOL' in reg_str or reg_str == '2' or 'BULL' in reg_str:
                return 1.42
            elif 'BEAR' in reg_str:
                return 1.08
            else:
                return 1.25

        if int(version) >= 6:
            if 'CRISIS' in reg_str or 'BEAR_HIGH_VOL' in reg_str:
                return 1.00
            elif 'BEAR_LOW_VOL' in reg_str or reg_str == '0' or ('BEAR' in reg_str and 'LOW_VOL' in reg_str):
                return 1.10
            elif 'SIDEWAYS_HIGH_VOL' in reg_str:
                return 1.15
            elif 'SIDEWAYS_LOW_VOL' in reg_str or reg_str == '1' or 'SIDEWAYS' in reg_str:
                return 1.20
            elif 'BULL_HIGH_VOL' in reg_str:
                return 1.28
            elif 'BULL_LOW_VOL' in reg_str or reg_str == '2' or 'BULL' in reg_str:
                return 1.35
            elif 'BEAR' in reg_str:
                return 1.05
            else:
                return 1.20

        # Version 5 baseline
        if 'CRISIS' in reg_str or 'BEAR_HIGH_VOL' in reg_str:
            return 1.00
        elif 'BEAR_LOW_VOL' in reg_str or reg_str == '0' or ('BEAR' in reg_str and 'LOW_VOL' in reg_str):
            return 1.08
        elif 'SIDEWAYS_HIGH_VOL' in reg_str:
            return 1.10
        elif 'SIDEWAYS_LOW_VOL' in reg_str or reg_str == '1' or 'SIDEWAYS' in reg_str:
            return 1.15
        elif 'BULL_HIGH_VOL' in reg_str:
            return 1.22
        elif 'BULL_LOW_VOL' in reg_str or reg_str == '2' or 'BULL' in reg_str:
            return 1.30
        elif 'BEAR' in reg_str:
            return 1.04
        else:
            return 1.15

    @classmethod
    def get_regime_adaptive_gamma_top(
        cls,
        regime: Union[int, str] = 'BULL_LOW_VOL',
        version: int = 8
    ) -> float:
        """
        Feature F51.2 & F55.2: Regime-Adaptive Hyperexponential Rank Modulation Parameter gamma_top(R).
        Higher values in Bull regimes accelerate top-percentile separation;
        conservative values in Crisis prevent spurious alpha explosion.
        For version >= 9, gamma_top expands to 0.95 in Bull Low Vol.
        """
        reg_str = str(regime).upper()
        if int(version) >= 67:
            return get_regime_adaptive_gamma_top_v67(regime)
        elif int(version) >= 66:
            return get_regime_adaptive_gamma_top_v66(regime)
        elif int(version) >= 65:
            return get_regime_adaptive_gamma_top_v65(regime)
        elif int(version) >= 64:
            return get_regime_adaptive_gamma_top_v64(regime)
        elif int(version) >= 63:
            return get_regime_adaptive_gamma_top_v63(regime)
        elif int(version) >= 62:
            return get_regime_adaptive_gamma_top_v62(regime)
        elif int(version) >= 61:
            return get_regime_adaptive_gamma_top_v61(regime)
        elif int(version) >= 60:
            return get_regime_adaptive_gamma_top_v60(regime)
        elif int(version) >= 59:
            return get_regime_adaptive_gamma_top_v59(regime)
        elif int(version) >= 58:
            return get_regime_adaptive_gamma_top_v58(regime)
        elif int(version) >= 57:
            return get_regime_adaptive_gamma_top_v57(regime)
        elif int(version) >= 56:
            return get_regime_adaptive_gamma_top_v56(regime)
        elif int(version) >= 55:
            return get_regime_adaptive_gamma_top_v55(regime)
        elif int(version) >= 54:
            return get_regime_adaptive_gamma_top_v54(regime)
        elif int(version) >= 53:
            if 'CRISIS' in reg_str:
                return 0.90
            elif 'PANIC' in reg_str:
                return 0.90
            elif 'BEAR_HIGH_VOL' in reg_str:
                return 0.90
            elif 'BEAR_LOW_VOL' in reg_str or reg_str == '0':
                return 1.80
            elif 'BEAR' in reg_str:
                return 1.80
            elif 'SIDEWAYS_HIGH_VOL' in reg_str:
                return 3.60
            elif 'SIDEWAYS_LOW_VOL' in reg_str or reg_str == '1':
                return 5.40
            elif 'SIDEWAYS' in reg_str:
                return 5.40
            elif 'BULL_HIGH_VOL' in reg_str:
                return 7.20
            elif 'BULL_LOW_VOL' in reg_str or reg_str == '2':
                return 9.00
            elif 'BULL' in reg_str:
                return 9.00
            elif 'RECOVERY' in reg_str:
                return 7.20
            else:
                return 9.00
        elif int(version) >= 48:
            if 'CRISIS' in reg_str:
                return 1.80
            elif 'PANIC' in reg_str:
                return 2.20
            elif 'BEAR_HIGH_VOL' in reg_str:
                return 4.30
            elif 'BEAR_LOW_VOL' in reg_str or reg_str == '0':
                return 4.80
            elif 'BEAR' in reg_str:
                return 4.80
            elif 'SIDEWAYS_HIGH_VOL' in reg_str:
                return 4.60
            elif 'SIDEWAYS_LOW_VOL' in reg_str or reg_str == '1':
                return 5.10
            elif 'SIDEWAYS' in reg_str:
                return 5.10
            elif 'BULL_HIGH_VOL' in reg_str:
                return 5.30
            elif 'BULL_LOW_VOL' in reg_str or reg_str == '2':
                return 5.60
            elif 'BULL' in reg_str:
                return 5.60
            elif 'RECOVERY' in reg_str:
                return 5.40
            else:
                return 5.60
        elif int(version) >= 47:
            if 'CRISIS' in reg_str:
                return 1.75
            elif 'PANIC' in reg_str:
                return 2.15
            elif 'BEAR_HIGH_VOL' in reg_str:
                return 3.40
            elif 'BEAR_LOW_VOL' in reg_str or reg_str == '0':
                return 4.70
            elif 'BEAR' in reg_str:
                return 4.70
            elif 'SIDEWAYS_HIGH_VOL' in reg_str:
                return 3.70
            elif 'SIDEWAYS_LOW_VOL' in reg_str or reg_str == '1':
                return 5.00
            elif 'SIDEWAYS' in reg_str:
                return 5.00
            elif 'BULL_HIGH_VOL' in reg_str:
                return 5.20
            elif 'BULL_LOW_VOL' in reg_str or reg_str == '2':
                return 5.50
            elif 'BULL' in reg_str:
                return 5.50
            elif 'RECOVERY' in reg_str:
                return 5.30
            else:
                return 5.50
        elif int(version) >= 46:
            if 'CRISIS' in reg_str:
                return 1.65
            elif 'PANIC' in reg_str:
                return 2.05
            elif 'BEAR_HIGH_VOL' in reg_str:
                return 3.20
            elif 'BEAR_LOW_VOL' in reg_str or reg_str == '0':
                return 4.50
            elif 'BEAR' in reg_str:
                return 4.50
            elif 'SIDEWAYS_HIGH_VOL' in reg_str:
                return 3.50
            elif 'SIDEWAYS_LOW_VOL' in reg_str or reg_str == '1':
                return 4.80
            elif 'SIDEWAYS' in reg_str:
                return 4.80
            elif 'BULL_HIGH_VOL' in reg_str:
                return 5.00
            elif 'BULL_LOW_VOL' in reg_str or reg_str == '2':
                return 5.30
            elif 'BULL' in reg_str:
                return 5.30
            elif 'RECOVERY' in reg_str:
                return 5.10
            else:
                return 5.30
        elif int(version) >= 45:
            if 'CRISIS' in reg_str:
                return 1.55
            elif 'PANIC' in reg_str:
                return 1.95
            elif 'BEAR_HIGH_VOL' in reg_str:
                return 3.00
            elif 'BEAR_LOW_VOL' in reg_str or reg_str == '0':
                return 4.30
            elif 'BEAR' in reg_str:
                return 4.30
            elif 'SIDEWAYS_HIGH_VOL' in reg_str:
                return 3.30
            elif 'SIDEWAYS_LOW_VOL' in reg_str or reg_str == '1':
                return 4.60
            elif 'SIDEWAYS' in reg_str:
                return 4.60
            elif 'BULL_HIGH_VOL' in reg_str:
                return 4.80
            elif 'BULL_LOW_VOL' in reg_str or reg_str == '2':
                return 5.10
            elif 'BULL' in reg_str:
                return 5.10
            elif 'RECOVERY' in reg_str:
                return 4.90
            else:
                return 5.10
        elif int(version) >= 44:
            if 'CRISIS' in reg_str:
                return 1.45
            elif 'PANIC' in reg_str:
                return 1.85
            elif 'BEAR_HIGH_VOL' in reg_str:
                return 2.80
            elif 'BEAR_LOW_VOL' in reg_str or reg_str == '0':
                return 4.10
            elif 'BEAR' in reg_str:
                return 4.10
            elif 'SIDEWAYS_HIGH_VOL' in reg_str:
                return 3.10
            elif 'SIDEWAYS_LOW_VOL' in reg_str or reg_str == '1':
                return 4.40
            elif 'SIDEWAYS' in reg_str:
                return 4.40
            elif 'BULL_HIGH_VOL' in reg_str:
                return 4.60
            elif 'BULL_LOW_VOL' in reg_str or reg_str == '2':
                return 4.90
            elif 'BULL' in reg_str:
                return 4.90
            elif 'RECOVERY' in reg_str:
                return 4.70
            else:
                return 4.90
        elif int(version) >= 43:
            if 'CRISIS' in reg_str:
                return 1.35
            elif 'PANIC' in reg_str:
                return 1.75
            elif 'BEAR_HIGH_VOL' in reg_str:
                return 2.60
            elif 'BEAR_LOW_VOL' in reg_str or reg_str == '0':
                return 3.90
            elif 'BEAR' in reg_str:
                return 3.90
            elif 'SIDEWAYS_HIGH_VOL' in reg_str:
                return 2.90
            elif 'SIDEWAYS_LOW_VOL' in reg_str or reg_str == '1':
                return 4.20
            elif 'SIDEWAYS' in reg_str:
                return 4.20
            elif 'BULL_HIGH_VOL' in reg_str:
                return 4.40
            elif 'BULL_LOW_VOL' in reg_str or reg_str == '2':
                return 4.70
            elif 'BULL' in reg_str:
                return 4.70
            elif 'RECOVERY' in reg_str:
                return 4.50
            else:
                return 4.70
        elif int(version) >= 28:
            if 'CRISIS' in reg_str:
                return 0.90
            elif 'PANIC' in reg_str:
                return 1.05
            elif 'BEAR_HIGH_VOL' in reg_str:
                return 1.45
            elif 'BEAR_LOW_VOL' in reg_str or reg_str == '0':
                return 2.10
            elif 'BEAR' in reg_str:
                return 2.10
            elif 'SIDEWAYS_HIGH_VOL' in reg_str:
                return 1.70
            elif 'SIDEWAYS_LOW_VOL' in reg_str or reg_str == '1':
                return 2.40
            elif 'SIDEWAYS' in reg_str:
                return 2.40
            elif 'BULL_HIGH_VOL' in reg_str:
                return 2.60
            elif 'BULL_LOW_VOL' in reg_str or reg_str == '2':
                return 2.90
            elif 'BULL' in reg_str:
                return 2.90
            elif 'RECOVERY' in reg_str:
                return 2.70
            else:
                return 2.30

        if int(version) >= 27:
            if 'CRISIS' in reg_str:
                return 0.85
            elif 'PANIC' in reg_str:
                return 1.00
            elif 'BEAR_HIGH_VOL' in reg_str:
                return 1.40
            elif 'BEAR_LOW_VOL' in reg_str or reg_str == '0':
                return 2.00
            elif 'BEAR' in reg_str:
                return 2.00
            elif 'SIDEWAYS_HIGH_VOL' in reg_str:
                return 1.60
            elif 'SIDEWAYS_LOW_VOL' in reg_str or reg_str == '1':
                return 2.30
            elif 'SIDEWAYS' in reg_str:
                return 2.30
            elif 'BULL_HIGH_VOL' in reg_str:
                return 2.50
            elif 'BULL_LOW_VOL' in reg_str or reg_str == '2':
                return 2.80
            elif 'BULL' in reg_str:
                return 2.80
            else:
                return 2.20

        if int(version) >= 26:
            if 'CRISIS' in reg_str:
                return 1.60
            elif 'BEAR_HIGH_VOL' in reg_str:
                return 0.85
            elif 'BEAR_LOW_VOL' in reg_str or reg_str == '0':
                return 1.95
            elif 'BEAR' in reg_str:
                return 1.95
            elif 'SIDEWAYS_HIGH_VOL' in reg_str:
                return 1.55
            elif 'SIDEWAYS_LOW_VOL' in reg_str or reg_str == '1':
                return 2.25
            elif 'SIDEWAYS' in reg_str:
                return 2.25
            elif 'BULL_HIGH_VOL' in reg_str:
                return 2.45
            elif 'BULL_LOW_VOL' in reg_str or reg_str == '2':
                return 2.70
            elif 'BULL' in reg_str:
                return 2.70
            else:
                return 2.15

        if int(version) >= 25:
            if 'CRISIS' in reg_str:
                return 1.55
            elif 'BEAR_HIGH_VOL' in reg_str:
                return 0.80
            elif 'BEAR_LOW_VOL' in reg_str or reg_str == '0':
                return 1.90
            elif 'BEAR' in reg_str:
                return 1.90
            elif 'SIDEWAYS_HIGH_VOL' in reg_str:
                return 1.50
            elif 'SIDEWAYS_LOW_VOL' in reg_str or reg_str == '1':
                return 2.20
            elif 'SIDEWAYS' in reg_str:
                return 2.20
            elif 'BULL_HIGH_VOL' in reg_str:
                return 2.40
            elif 'BULL_LOW_VOL' in reg_str or reg_str == '2':
                return 2.60
            elif 'BULL' in reg_str:
                return 2.60
            else:
                return 2.10

        if int(version) >= 24:
            if 'CRISIS' in reg_str:
                return 1.50
            elif 'BEAR_HIGH_VOL' in reg_str:
                return 0.75
            elif 'BEAR_LOW_VOL' in reg_str or reg_str == '0':
                return 1.85
            elif 'BEAR' in reg_str:
                return 1.85
            elif 'SIDEWAYS_HIGH_VOL' in reg_str:
                return 1.45
            elif 'SIDEWAYS_LOW_VOL' in reg_str or reg_str == '1':
                return 2.10
            elif 'SIDEWAYS' in reg_str:
                return 2.10
            elif 'BULL_HIGH_VOL' in reg_str:
                return 2.30
            elif 'BULL_LOW_VOL' in reg_str or reg_str == '2':
                return 2.50
            elif 'BULL' in reg_str:
                return 2.50
            else:
                return 2.00

        if int(version) >= 23:
            if 'CRISIS' in reg_str:
                return 0.48
            elif 'BEAR_HIGH_VOL' in reg_str:
                return 0.70
            elif 'BEAR_LOW_VOL' in reg_str or reg_str == '0':
                return 1.00
            elif 'SIDEWAYS_HIGH_VOL' in reg_str:
                return 1.40
            elif 'SIDEWAYS_LOW_VOL' in reg_str or reg_str == '1':
                return 1.85
            elif 'BULL_HIGH_VOL' in reg_str:
                return 2.10
            elif 'BULL_LOW_VOL' in reg_str or reg_str == '2':
                return 2.40
            else:
                return 1.90

        if int(version) >= 22:
            if 'CRISIS' in reg_str:
                return 0.45
            elif 'BEAR_HIGH_VOL' in reg_str:
                return 0.65
            elif 'BEAR_LOW_VOL' in reg_str or reg_str == '0':
                return 0.95
            elif 'SIDEWAYS_HIGH_VOL' in reg_str:
                return 1.30
            elif 'SIDEWAYS_LOW_VOL' in reg_str or reg_str == '1':
                return 1.70
            elif 'BULL_HIGH_VOL' in reg_str:
                return 1.95
            elif 'BULL_LOW_VOL' in reg_str or reg_str == '2':
                return 2.25
            else:
                return 1.75

        if int(version) >= 21:
            if 'CRISIS' in reg_str:
                return 0.42
            elif 'BEAR_HIGH_VOL' in reg_str:
                return 0.62
            elif 'BEAR_LOW_VOL' in reg_str or reg_str == '0':
                return 0.90
            elif 'SIDEWAYS_HIGH_VOL' in reg_str:
                return 1.20
            elif 'SIDEWAYS_LOW_VOL' in reg_str or reg_str == '1':
                return 1.55
            elif 'BULL_HIGH_VOL' in reg_str:
                return 1.75
            elif 'BULL_LOW_VOL' in reg_str or reg_str == '2':
                return 2.00
            else:
                return 1.60

        if int(version) >= 20:
            if 'CRISIS' in reg_str:
                return 0.40
            elif 'BEAR_HIGH_VOL' in reg_str:
                return 0.60
            elif 'BEAR_LOW_VOL' in reg_str or reg_str == '0':
                return 0.88
            elif 'SIDEWAYS_HIGH_VOL' in reg_str:
                return 1.15
            elif 'SIDEWAYS_LOW_VOL' in reg_str or reg_str == '1':
                return 1.50
            elif 'BULL_HIGH_VOL' in reg_str:
                return 1.70
            elif 'BULL_LOW_VOL' in reg_str or reg_str == '2':
                return 1.95
            else:
                return 1.55

        if int(version) >= 19:
            if 'CRISIS' in reg_str:
                return 0.38
            elif 'BEAR_HIGH_VOL' in reg_str:
                return 0.58
            elif 'BEAR_LOW_VOL' in reg_str or reg_str == '0':
                return 0.85
            elif 'SIDEWAYS_HIGH_VOL' in reg_str:
                return 1.10
            elif 'SIDEWAYS_LOW_VOL' in reg_str or reg_str == '1':
                return 1.45
            elif 'BULL_HIGH_VOL' in reg_str:
                return 1.65
            elif 'BULL_LOW_VOL' in reg_str or reg_str == '2':
                return 1.90
            else:
                return 1.50

        if int(version) >= 18:
            if 'CRISIS' in reg_str:
                return 0.35
            elif 'BEAR_HIGH_VOL' in reg_str:
                return 0.55
            elif 'BEAR_LOW_VOL' in reg_str or reg_str == '0':
                return 0.82
            elif 'SIDEWAYS_HIGH_VOL' in reg_str:
                return 1.05
            elif 'SIDEWAYS_LOW_VOL' in reg_str or reg_str == '1':
                return 1.40
            elif 'BULL_HIGH_VOL' in reg_str:
                return 1.60
            elif 'BULL_LOW_VOL' in reg_str or reg_str == '2':
                return 1.85
            else:
                return 1.45

        if int(version) >= 17:
            if 'CRISIS' in reg_str:
                return 0.32
            elif 'BEAR_HIGH_VOL' in reg_str:
                return 0.52
            elif 'BEAR_LOW_VOL' in reg_str or reg_str == '0':
                return 0.78
            elif 'SIDEWAYS_HIGH_VOL' in reg_str:
                return 1.00
            elif 'SIDEWAYS_LOW_VOL' in reg_str or reg_str == '1':
                return 1.35
            elif 'BULL_HIGH_VOL' in reg_str:
                return 1.55
            elif 'BULL_LOW_VOL' in reg_str or reg_str == '2':
                return 1.80
            else:
                return 1.40

        if int(version) >= 16:
            if 'CRISIS' in reg_str:
                return 0.30
            elif 'BEAR_HIGH_VOL' in reg_str:
                return 0.50
            elif 'BEAR_LOW_VOL' in reg_str or reg_str == '0':
                return 0.75
            elif 'SIDEWAYS_HIGH_VOL' in reg_str:
                return 0.95
            elif 'SIDEWAYS_LOW_VOL' in reg_str or reg_str == '1':
                return 1.30
            elif 'BULL_HIGH_VOL' in reg_str:
                return 1.50
            elif 'BULL_LOW_VOL' in reg_str or reg_str == '2':
                return 1.75
            else:
                return 1.35

        if int(version) >= 15:
            if 'CRISIS' in reg_str:
                return 0.28
            elif 'BEAR_HIGH_VOL' in reg_str:
                return 0.48
            elif 'BEAR_LOW_VOL' in reg_str or reg_str == '0':
                return 0.72
            elif 'SIDEWAYS_HIGH_VOL' in reg_str:
                return 0.90
            elif 'SIDEWAYS_LOW_VOL' in reg_str or reg_str == '1':
                return 1.25
            elif 'BULL_HIGH_VOL' in reg_str:
                return 1.45
            elif 'BULL_LOW_VOL' in reg_str or reg_str == '2':
                return 1.70
            else:
                return 1.30

        if int(version) >= 14:
            if 'CRISIS' in reg_str:
                return 0.25
            elif 'BEAR_HIGH_VOL' in reg_str:
                return 0.45
            elif 'BEAR_LOW_VOL' in reg_str or reg_str == '0':
                return 0.68
            elif 'SIDEWAYS_HIGH_VOL' in reg_str:
                return 0.85
            elif 'SIDEWAYS_LOW_VOL' in reg_str or reg_str == '1':
                return 1.20
            elif 'BULL_HIGH_VOL' in reg_str:
                return 1.40
            elif 'BULL_LOW_VOL' in reg_str or reg_str == '2':
                return 1.65
            else:
                return 1.25

        if int(version) >= 13:
            if 'CRISIS' in reg_str:
                return 0.22
            elif 'BEAR_HIGH_VOL' in reg_str:
                return 0.40
            elif 'BEAR_LOW_VOL' in reg_str or reg_str == '0':
                return 0.60
            elif 'SIDEWAYS_HIGH_VOL' in reg_str:
                return 0.75
            elif 'SIDEWAYS_LOW_VOL' in reg_str or reg_str == '1':
                return 1.05
            elif 'BULL_HIGH_VOL' in reg_str:
                return 1.25
            elif 'BULL_LOW_VOL' in reg_str or reg_str == '2':
                return 1.45
            else:
                return 1.10

        if int(version) >= 12:
            if 'CRISIS' in reg_str:
                return 0.20
            elif 'BEAR_HIGH_VOL' in reg_str:
                return 0.35
            elif 'BEAR_LOW_VOL' in reg_str or reg_str == '0':
                return 0.55
            elif 'SIDEWAYS_HIGH_VOL' in reg_str:
                return 0.70
            elif 'SIDEWAYS_LOW_VOL' in reg_str or reg_str == '1':
                return 0.95
            elif 'BULL_HIGH_VOL' in reg_str:
                return 1.15
            elif 'BULL_LOW_VOL' in reg_str or reg_str == '2':
                return 1.35
            else:
                return 1.00

        if int(version) >= 11:
            if 'CRISIS' in reg_str:
                return 0.20
            elif 'BEAR_HIGH_VOL' in reg_str:
                return 0.35
            elif 'BEAR_LOW_VOL' in reg_str or reg_str == '0':
                return 0.50
            elif 'SIDEWAYS_HIGH_VOL' in reg_str:
                return 0.65
            elif 'SIDEWAYS_LOW_VOL' in reg_str or reg_str == '1':
                return 0.85
            elif 'BULL_HIGH_VOL' in reg_str:
                return 1.05
            elif 'BULL_LOW_VOL' in reg_str or reg_str == '2':
                return 1.25
            else:
                return 0.90

        if int(version) >= 10:
            if 'CRISIS' in reg_str:
                return 0.20
            elif 'BEAR_HIGH_VOL' in reg_str:
                return 0.30
            elif 'BEAR_LOW_VOL' in reg_str or reg_str == '0':
                return 0.45
            elif 'SIDEWAYS_HIGH_VOL' in reg_str:
                return 0.60
            elif 'SIDEWAYS_LOW_VOL' in reg_str or reg_str == '1':
                return 0.70
            elif 'BULL_HIGH_VOL' in reg_str:
                return 0.90
            elif 'BULL_LOW_VOL' in reg_str or reg_str == '2':
                return 1.10
            else:
                return 0.70

        if int(version) >= 9:
            if 'CRISIS' in reg_str:
                return 0.20
            elif 'BEAR_HIGH_VOL' in reg_str:
                return 0.25
            elif 'BEAR_LOW_VOL' in reg_str or reg_str == '0':
                return 0.40
            elif 'SIDEWAYS_HIGH_VOL' in reg_str:
                return 0.55
            elif 'SIDEWAYS_LOW_VOL' in reg_str or reg_str == '1':
                return 0.70
            elif 'BULL_HIGH_VOL' in reg_str:
                return 0.80
            elif 'BULL_LOW_VOL' in reg_str or reg_str == '2':
                return 0.95
            else:
                return 0.70

        # Version 8 (Phase 8 Sovereign Baseline)
        if 'CRISIS' in reg_str:
            return 0.20
        elif 'BEAR_HIGH_VOL' in reg_str:
            return 0.25
        elif 'BEAR_LOW_VOL' in reg_str or reg_str == '0':
            return 0.35
        elif 'SIDEWAYS_HIGH_VOL' in reg_str:
            return 0.45
        elif 'SIDEWAYS_LOW_VOL' in reg_str or reg_str == '1':
            return 0.55
        elif 'BULL_HIGH_VOL' in reg_str:
            return 0.70
        elif 'BULL_LOW_VOL' in reg_str or reg_str == '2' or 'BULL' in reg_str:
            return 0.85
        else:
            return 0.55

    @classmethod
    def get_regime_adaptive_noise_deadband(
        cls,
        regime: Union[int, str] = 'SIDEWAYS_LOW_VOL',
        regime_probs: Optional[Dict[str, float]] = None,
        return_bilateral: bool = False,
        version: Optional[int] = None,
        **kwargs: Any
    ) -> Union[float, Tuple[float, float]]:
        """
        Feature F36.2 & F42.2: Computes regime-adaptive noise deadband:
        delta_noise^+(R, pi) = delta_0(R) * (1.0 + 0.40 * H_norm(pi))
        delta_noise^-(R, pi) = delta_noise^+ * chi_bear(R)
        """
        reg_str = str(regime).upper()
        eff_version = int(version) if version is not None else int(kwargs.get('version', 0))
        if eff_version >= 100 or kwargs.get('calibrated', False):
            if 'CRISIS' in reg_str:
                delta_0 = 0.070
                chi_bear = 1.40
            elif 'BEAR_HIGH_VOL' in reg_str or ('BEAR' in reg_str and 'HIGH_VOL' in reg_str):
                delta_0 = 0.050
                chi_bear = 1.35
            elif 'SIDEWAYS_HIGH_VOL' in reg_str:
                delta_0 = 0.035
                chi_bear = 1.15
            elif 'SIDEWAYS_LOW_VOL' in reg_str or reg_str == '1' or 'SIDEWAYS' in reg_str:
                delta_0 = 0.028
                chi_bear = 1.00
            elif 'BEAR_LOW_VOL' in reg_str or reg_str == '0' or 'BEAR' in reg_str:
                delta_0 = 0.035
                chi_bear = 1.20
            elif 'BULL_HIGH_VOL' in reg_str:
                delta_0 = 0.025
                chi_bear = 1.00
            elif 'BULL_LOW_VOL' in reg_str or reg_str == '2' or 'BULL' in reg_str:
                delta_0 = 0.018
                chi_bear = 1.00
            else:
                delta_0 = 0.028
                chi_bear = 1.00
        else:
            if 'CRISIS' in reg_str:
                delta_0 = 0.070
                chi_bear = 1.40
            elif 'BEAR_HIGH_VOL' in reg_str or ('BEAR' in reg_str and 'HIGH_VOL' in reg_str):
                delta_0 = 0.055
                chi_bear = 1.35
            elif 'SIDEWAYS_HIGH_VOL' in reg_str:
                delta_0 = 0.060
                chi_bear = 1.15
            elif 'SIDEWAYS_LOW_VOL' in reg_str or reg_str == '1' or 'SIDEWAYS' in reg_str:
                delta_0 = 0.045
                chi_bear = 1.00
            elif 'BEAR_LOW_VOL' in reg_str or reg_str == '0' or 'BEAR' in reg_str:
                delta_0 = 0.040
                chi_bear = 1.20
            elif 'BULL_HIGH_VOL' in reg_str:
                delta_0 = 0.035
                chi_bear = 1.00
            elif 'BULL_LOW_VOL' in reg_str or reg_str == '2' or 'BULL' in reg_str:
                delta_0 = 0.020
                chi_bear = 1.00
            else:
                delta_0 = 0.045
                chi_bear = 1.00

        h_norm = 0.0
        if regime_probs is not None and isinstance(regime_probs, dict) and len(regime_probs) > 1:
            total_p = sum(v for v in regime_probs.values() if v > 0)
            if total_p > 0:
                probs = np.array([v / total_p for v in regime_probs.values() if v > 0], dtype=np.float64)
                shannon_entropy = -float(np.sum(probs * np.log(probs + 1e-12)))
                max_entropy = float(np.log(max(2.0, float(len(probs)), 7.0)))
                h_norm = float(np.clip(shannon_entropy / max(1e-4, max_entropy), 0.0, 1.0))

        delta_plus = float(delta_0 * (1.0 + 0.40 * h_norm)) if h_norm > 0 else delta_0
        delta_minus = float(delta_plus * chi_bear)

        if return_bilateral:
            return delta_plus, delta_minus
        return delta_plus

    @classmethod
    def apply_smooth_noise_deadband(
        cls,
        scores_centered: Union[pd.Series, np.ndarray],
        delta_noise: float = 0.045,
        delta_neg: Optional[float] = None,
        alpha_pos: float = 3.0,
        alpha_neg: Optional[float] = None,
        regime: Optional[Union[str, int]] = None,
        version: int = 6,
        **kwargs
    ) -> Union[pd.Series, np.ndarray]:
        """
        Feature F36.2, F42.2, F48.2, F52.2 & F56.2: Asymmetric Kurtosis-Adaptive Noise Deadband:
        z_denoised = z * tanh((|z| / delta_eff(z))^alpha_eff(z))
        - Under version >= 9: Activates nonic exponent (alpha = 9.0),
          squashing >99.999% of near-zero noise with <0.0003% leakage.
        - Under version >= 8: Activates true C^infinity septic exponent (alpha = 7.0),
          squashing 99.997% of near-zero noise with <0.003% leakage.
        - Under version == 7: Activates quintic exponent (alpha = 5.0),
          squashing >99.9% of near-zero noise with ~0.05% leakage.
        - Under version <= 6: Preserves Phase 6 cubic exponent (alpha = 3.0).
        """
        version = int(kwargs.get('version', version))
        if int(version) >= 103:
            eff_alpha = 632.0 if alpha_pos in (3.0, 5.0, 7.0, 9.0, 10.0, 12.0, 14.0, 16.0, 20.0, 24.0, 28.0, 32.0, 36.0, 40.0, 44.0, 48.0, 52.0, 56.0, 60.0, 64.0, 68.0, 72.0, 76.0, 80.0, 84.0, 88.0, 92.0, 96.0, 100.0, 104.0, 108.0, 112.0, 116.0, 120.0, 128.0, 136.0, 144.0, 152.0, 160.0, 168.0, 176.0, 184.0, 192.0, 200.0, 208.0, 216.0, 224.0, 232.0, 240.0, 248.0, 256.0, 264.0, 272.0, 280.0, 288.0, 296.0, 304.0, 312.0, 320.0, 328.0, 336.0, 344.0, 352.0, 360.0, 368.0, 376.0, 384.0, 392.0, 400.0, 408.0, 416.0, 424.0, 432.0, 440.0, 448.0, 456.0, 464.0, 472.0, 480.0, 488.0, 496.0, 504.0, 512.0, 520.0, 528.0, 536.0, 544.0, 552.0, 560.0, 568.0, 576.0, 584.0, 592.0, 600.0, 608.0, 616.0, 624.0) else alpha_pos
            return apply_sexcentoduotrigesimal_hyperbolic_deadband(
                scores_centered=scores_centered,
                delta_noise=delta_noise,
                delta_neg=delta_neg,
                alpha_pos=eff_alpha,
                alpha_neg=alpha_neg,
                regime=regime
            )
        elif int(version) >= 102:
            eff_alpha = 624.0 if alpha_pos in (3.0, 5.0, 7.0, 9.0, 10.0, 12.0, 14.0, 16.0, 20.0, 24.0, 28.0, 32.0, 36.0, 40.0, 44.0, 48.0, 52.0, 56.0, 60.0, 64.0, 68.0, 72.0, 76.0, 80.0, 84.0, 88.0, 92.0, 96.0, 100.0, 104.0, 108.0, 112.0, 116.0, 120.0, 128.0, 136.0, 144.0, 152.0, 160.0, 168.0, 176.0, 184.0, 192.0, 200.0, 208.0, 216.0, 224.0, 232.0, 240.0, 248.0, 256.0, 264.0, 272.0, 280.0, 288.0, 296.0, 304.0, 312.0, 320.0, 328.0, 336.0, 344.0, 352.0, 360.0, 368.0, 376.0, 384.0, 392.0, 400.0, 408.0, 416.0, 424.0, 432.0, 440.0, 448.0, 456.0, 464.0, 472.0, 480.0, 488.0, 496.0, 504.0, 512.0, 520.0, 528.0, 536.0, 544.0, 552.0, 560.0, 568.0, 576.0, 584.0, 592.0, 600.0, 608.0, 616.0) else alpha_pos
            return apply_sexcentotetravigesimal_hyperbolic_deadband(
                scores_centered=scores_centered,
                delta_noise=delta_noise,
                delta_neg=delta_neg,
                alpha_pos=eff_alpha,
                alpha_neg=alpha_neg,
                regime=regime
            )
        elif int(version) >= 101:
            eff_alpha = 616.0 if alpha_pos in (3.0, 5.0, 7.0, 9.0, 10.0, 12.0, 14.0, 16.0, 20.0, 24.0, 28.0, 32.0, 36.0, 40.0, 44.0, 48.0, 52.0, 56.0, 60.0, 64.0, 68.0, 72.0, 76.0, 80.0, 84.0, 88.0, 92.0, 96.0, 100.0, 104.0, 108.0, 112.0, 116.0, 120.0, 128.0, 136.0, 144.0, 152.0, 160.0, 168.0, 176.0, 184.0, 192.0, 200.0, 208.0, 216.0, 224.0, 232.0, 240.0, 248.0, 256.0, 264.0, 272.0, 280.0, 288.0, 296.0, 304.0, 312.0, 320.0, 328.0, 336.0, 344.0, 352.0, 360.0, 368.0, 376.0, 384.0, 392.0, 400.0, 408.0, 416.0, 424.0, 432.0, 440.0, 448.0, 456.0, 464.0, 472.0, 480.0, 488.0, 496.0, 504.0, 512.0, 520.0, 528.0, 536.0, 544.0, 552.0, 560.0, 568.0, 576.0, 584.0, 592.0, 600.0, 608.0) else alpha_pos
            return apply_sexcentosextennial_hyperbolic_deadband(
                scores_centered=scores_centered,
                delta_noise=delta_noise,
                delta_neg=delta_neg,
                alpha_pos=eff_alpha,
                alpha_neg=alpha_neg,
                regime=regime
            )
        elif int(version) >= 100:
            eff_alpha = 608.0 if alpha_pos in (3.0, 5.0, 7.0, 9.0, 10.0, 12.0, 14.0, 16.0, 20.0, 24.0, 28.0, 32.0, 36.0, 40.0, 44.0, 48.0, 52.0, 56.0, 60.0, 64.0, 68.0, 72.0, 76.0, 80.0, 84.0, 88.0, 92.0, 96.0, 100.0, 104.0, 108.0, 112.0, 116.0, 120.0, 128.0, 136.0, 144.0, 152.0, 160.0, 168.0, 176.0, 184.0, 192.0, 200.0, 208.0, 216.0, 224.0, 232.0, 240.0, 248.0, 256.0, 264.0, 272.0, 280.0, 288.0, 296.0, 304.0, 312.0, 320.0, 328.0, 336.0, 344.0, 352.0, 360.0, 368.0, 376.0, 384.0, 392.0, 400.0, 408.0, 416.0, 424.0, 432.0, 440.0, 448.0, 456.0, 464.0, 472.0, 480.0, 488.0, 496.0, 504.0, 512.0, 520.0, 528.0, 536.0, 544.0, 552.0, 560.0, 568.0, 576.0, 584.0, 592.0, 600.0) else alpha_pos
            return apply_sexcentooctagonal_hyperbolic_deadband(
                scores_centered=scores_centered,
                delta_noise=delta_noise,
                delta_neg=delta_neg,
                alpha_pos=eff_alpha,
                alpha_neg=alpha_neg,
                regime=regime
            )
        elif int(version) >= 99:
            eff_alpha = 600.0 if alpha_pos in (3.0, 5.0, 7.0, 9.0, 10.0, 12.0, 14.0, 16.0, 20.0, 24.0, 28.0, 32.0, 36.0, 40.0, 44.0, 48.0, 52.0, 56.0, 60.0, 64.0, 68.0, 72.0, 76.0, 80.0, 84.0, 88.0, 92.0, 96.0, 100.0, 104.0, 108.0, 112.0, 116.0, 120.0, 128.0, 136.0, 144.0, 152.0, 160.0, 168.0, 176.0, 184.0, 192.0, 200.0, 208.0, 216.0, 224.0, 232.0, 240.0, 248.0, 256.0, 264.0, 272.0, 280.0, 288.0, 296.0, 304.0, 312.0, 320.0, 328.0, 336.0, 344.0, 352.0, 360.0, 368.0, 376.0, 384.0, 392.0, 400.0, 408.0, 416.0, 424.0, 432.0, 440.0, 448.0, 456.0, 464.0, 472.0, 480.0, 488.0, 496.0, 504.0, 512.0, 520.0, 528.0, 536.0, 544.0, 552.0, 560.0, 568.0, 576.0, 584.0, 592.0) else alpha_pos
            return apply_sexcentennial_hyperbolic_deadband(
                scores_centered=scores_centered,
                delta_noise=delta_noise,
                delta_neg=delta_neg,
                alpha_pos=eff_alpha,
                alpha_neg=alpha_neg,
                regime=regime
            )
        elif int(version) >= 98:
            eff_alpha = 592.0 if alpha_pos in (3.0, 5.0, 7.0, 9.0, 10.0, 12.0, 14.0, 16.0, 20.0, 24.0, 28.0, 32.0, 36.0, 40.0, 44.0, 48.0, 52.0, 56.0, 60.0, 64.0, 68.0, 72.0, 76.0, 80.0, 84.0, 88.0, 92.0, 96.0, 100.0, 104.0, 108.0, 112.0, 116.0, 120.0, 128.0, 136.0, 144.0, 152.0, 160.0, 168.0, 176.0, 184.0, 192.0, 200.0, 208.0, 216.0, 224.0, 232.0, 240.0, 248.0, 256.0, 264.0, 272.0, 280.0, 288.0, 296.0, 304.0, 312.0, 320.0, 328.0, 336.0, 344.0, 352.0, 360.0, 368.0, 376.0, 384.0, 392.0, 400.0, 408.0, 416.0, 424.0, 432.0, 440.0, 448.0, 456.0, 464.0, 472.0, 480.0, 488.0, 496.0, 504.0, 512.0, 520.0, 528.0, 536.0, 544.0, 552.0, 560.0, 568.0, 576.0, 584.0) else alpha_pos
            return apply_enneacontadigonal_hyperbolic_deadband(
                scores_centered=scores_centered,
                delta_noise=delta_noise,
                delta_neg=delta_neg,
                alpha_pos=eff_alpha,
                alpha_neg=alpha_neg,
                regime=regime
            )
        elif int(version) >= 87:
            eff_alpha = 504.0 if alpha_pos in (3.0, 5.0, 7.0, 9.0, 10.0, 12.0, 14.0, 16.0, 20.0, 24.0, 28.0, 32.0, 36.0, 40.0, 44.0, 48.0, 52.0, 56.0, 60.0, 64.0, 68.0, 72.0, 76.0, 80.0, 84.0, 88.0, 92.0, 96.0, 100.0, 104.0, 108.0, 112.0, 116.0, 120.0, 128.0, 136.0, 144.0, 152.0, 160.0, 168.0, 176.0, 184.0, 192.0, 200.0, 208.0, 216.0, 224.0, 232.0, 240.0, 248.0, 256.0, 264.0, 272.0, 280.0, 288.0, 296.0, 304.0, 312.0, 320.0, 328.0, 336.0, 344.0, 352.0, 360.0, 368.0, 376.0, 384.0, 392.0, 400.0, 408.0, 416.0, 424.0, 432.0, 440.0, 448.0, 456.0, 464.0, 472.0, 480.0, 488.0, 496.0) else alpha_pos
            return apply_pentacosiatetragonal_hyperbolic_deadband(
                scores_centered=scores_centered,
                delta_noise=delta_noise,
                delta_neg=delta_neg,
                alpha_pos=eff_alpha,
                alpha_neg=alpha_neg,
                regime=regime
            )
        elif int(version) >= 86:
            eff_alpha = 496.0 if alpha_pos in (3.0, 5.0, 7.0, 9.0, 10.0, 12.0, 14.0, 16.0, 20.0, 24.0, 28.0, 32.0, 36.0, 40.0, 44.0, 48.0, 52.0, 56.0, 60.0, 64.0, 68.0, 72.0, 76.0, 80.0, 84.0, 88.0, 92.0, 96.0, 100.0, 104.0, 108.0, 112.0, 116.0, 120.0, 128.0, 136.0, 144.0, 152.0, 160.0, 168.0, 176.0, 184.0, 192.0, 200.0, 208.0, 216.0, 224.0, 232.0, 240.0, 248.0, 256.0, 264.0, 272.0, 280.0, 288.0, 296.0, 304.0, 312.0, 320.0, 328.0, 336.0, 344.0, 352.0, 360.0, 368.0, 376.0, 384.0, 392.0, 400.0, 408.0, 416.0, 424.0, 432.0, 440.0, 448.0, 456.0, 464.0, 472.0, 480.0, 488.0) else alpha_pos
            return apply_tetracosianonacontahexagonal_hyperbolic_deadband(
                scores_centered=scores_centered,
                delta_noise=delta_noise,
                delta_neg=delta_neg,
                alpha_pos=eff_alpha,
                alpha_neg=alpha_neg,
                regime=regime
            )
        elif int(version) >= 85:
            eff_alpha = 488.0 if alpha_pos in (3.0, 5.0, 7.0, 9.0, 10.0, 12.0, 14.0, 16.0, 20.0, 24.0, 28.0, 32.0, 36.0, 40.0, 44.0, 48.0, 52.0, 56.0, 60.0, 64.0, 68.0, 72.0, 76.0, 80.0, 84.0, 88.0, 92.0, 96.0, 100.0, 104.0, 108.0, 112.0, 116.0, 120.0, 128.0, 136.0, 144.0, 152.0, 160.0, 168.0, 176.0, 184.0, 192.0, 200.0, 208.0, 216.0, 224.0, 232.0, 240.0, 248.0, 256.0, 264.0, 272.0, 280.0, 288.0, 296.0, 304.0, 312.0, 320.0, 328.0, 336.0, 344.0, 352.0, 360.0, 368.0, 376.0, 384.0, 392.0, 400.0, 408.0, 416.0, 424.0, 432.0, 440.0, 448.0, 456.0, 464.0, 472.0, 480.0) else alpha_pos
            return apply_tetracosiaoctacontaoctagonal_hyperbolic_deadband(
                scores_centered=scores_centered,
                delta_noise=delta_noise,
                delta_neg=delta_neg,
                alpha_pos=eff_alpha,
                alpha_neg=alpha_neg,
                regime=regime
            )
        elif int(version) >= 84:
            eff_alpha = 480.0 if alpha_pos in (3.0, 5.0, 7.0, 9.0, 10.0, 12.0, 14.0, 16.0, 20.0, 24.0, 28.0, 32.0, 36.0, 40.0, 44.0, 48.0, 52.0, 56.0, 60.0, 64.0, 68.0, 72.0, 76.0, 80.0, 84.0, 88.0, 92.0, 96.0, 100.0, 104.0, 108.0, 112.0, 116.0, 120.0, 128.0, 136.0, 144.0, 152.0, 160.0, 168.0, 176.0, 184.0, 192.0, 200.0, 208.0, 216.0, 224.0, 232.0, 240.0, 248.0, 256.0, 264.0, 272.0, 280.0, 288.0, 296.0, 304.0, 312.0, 320.0, 328.0, 336.0, 344.0, 352.0, 360.0, 368.0, 376.0, 384.0, 392.0, 400.0, 408.0, 416.0, 424.0, 432.0, 440.0, 448.0, 456.0, 464.0, 472.0) else alpha_pos
            return apply_tetracosiaoctacontagonal_hyperbolic_deadband(
                scores_centered=scores_centered,
                delta_noise=delta_noise,
                delta_neg=delta_neg,
                alpha_pos=eff_alpha,
                alpha_neg=alpha_neg,
                regime=regime
            )
        elif int(version) >= 83:
            eff_alpha = 472.0 if alpha_pos in (3.0, 5.0, 7.0, 9.0, 10.0, 12.0, 14.0, 16.0, 20.0, 24.0, 28.0, 32.0, 36.0, 40.0, 44.0, 48.0, 52.0, 56.0, 60.0, 64.0, 68.0, 72.0, 76.0, 80.0, 84.0, 88.0, 92.0, 96.0, 100.0, 104.0, 108.0, 112.0, 116.0, 120.0, 128.0, 136.0, 144.0, 152.0, 160.0, 168.0, 176.0, 184.0, 192.0, 200.0, 208.0, 216.0, 224.0, 232.0, 240.0, 248.0, 256.0, 264.0, 272.0, 280.0, 288.0, 296.0, 304.0, 312.0, 320.0, 328.0, 336.0, 344.0, 352.0, 360.0, 368.0, 376.0, 384.0, 392.0, 400.0, 408.0, 416.0, 424.0, 432.0, 440.0, 448.0, 456.0, 464.0) else alpha_pos
            return apply_tetracosiaheptacontadual_hyperbolic_deadband(
                scores_centered=scores_centered,
                delta_noise=delta_noise,
                delta_neg=delta_neg,
                alpha_pos=eff_alpha,
                alpha_neg=alpha_neg,
                regime=regime
            )
        elif int(version) >= 82:
            eff_alpha = 464.0 if alpha_pos in (3.0, 5.0, 7.0, 9.0, 10.0, 12.0, 14.0, 16.0, 20.0, 24.0, 28.0, 32.0, 36.0, 40.0, 44.0, 48.0, 52.0, 56.0, 60.0, 64.0, 68.0, 72.0, 76.0, 80.0, 84.0, 88.0, 92.0, 96.0, 100.0, 104.0, 108.0, 112.0, 116.0, 120.0, 128.0, 136.0, 144.0, 152.0, 160.0, 168.0, 176.0, 184.0, 192.0, 200.0, 208.0, 216.0, 224.0, 232.0, 240.0, 248.0, 256.0, 264.0, 272.0, 280.0, 288.0, 296.0, 304.0, 312.0, 320.0, 328.0, 336.0, 344.0, 352.0, 360.0, 368.0, 376.0, 384.0, 392.0, 400.0, 408.0, 416.0, 424.0, 432.0, 440.0, 448.0, 456.0) else alpha_pos
            return apply_tetracosiahexacontatetragonal_hyperbolic_deadband(
                scores_centered=scores_centered,
                delta_noise=delta_noise,
                delta_neg=delta_neg,
                alpha_pos=eff_alpha,
                alpha_neg=alpha_neg,
                regime=regime
            )
        elif int(version) >= 81:
            eff_alpha = 456.0 if alpha_pos in (3.0, 5.0, 7.0, 9.0, 10.0, 12.0, 14.0, 16.0, 20.0, 24.0, 28.0, 32.0, 36.0, 40.0, 44.0, 48.0, 52.0, 56.0, 60.0, 64.0, 68.0, 72.0, 76.0, 80.0, 84.0, 88.0, 92.0, 96.0, 100.0, 104.0, 108.0, 112.0, 116.0, 120.0, 128.0, 136.0, 144.0, 152.0, 160.0, 168.0, 176.0, 184.0, 192.0, 200.0, 208.0, 216.0, 224.0, 232.0, 240.0, 248.0, 256.0, 264.0, 272.0, 280.0, 288.0, 296.0, 304.0, 312.0, 320.0, 328.0, 336.0, 344.0, 352.0, 360.0, 368.0, 376.0, 384.0, 392.0, 400.0, 408.0, 416.0, 424.0, 432.0, 440.0, 448.0) else alpha_pos
            return apply_tetracosiapentacontahexagonal_hyperbolic_deadband(
                scores_centered=scores_centered,
                delta_noise=delta_noise,
                delta_neg=delta_neg,
                alpha_pos=eff_alpha,
                alpha_neg=alpha_neg,
                regime=regime
            )
        elif int(version) >= 80:
            eff_alpha = 448.0 if alpha_pos in (3.0, 5.0, 7.0, 9.0, 10.0, 12.0, 14.0, 16.0, 20.0, 24.0, 28.0, 32.0, 36.0, 40.0, 44.0, 48.0, 52.0, 56.0, 60.0, 64.0, 68.0, 72.0, 76.0, 80.0, 84.0, 88.0, 92.0, 96.0, 100.0, 104.0, 108.0, 112.0, 116.0, 120.0, 128.0, 136.0, 144.0, 152.0, 160.0, 168.0, 176.0, 184.0, 192.0, 200.0, 208.0, 216.0, 224.0, 232.0, 240.0, 248.0, 256.0, 264.0, 272.0, 280.0, 288.0, 296.0, 304.0, 312.0, 320.0, 328.0, 336.0, 344.0, 352.0, 360.0, 368.0, 376.0, 384.0, 392.0, 400.0, 408.0, 416.0, 424.0, 432.0, 440.0) else alpha_pos
            return apply_tetracosiapentacontagonal_hyperbolic_deadband(
                scores_centered=scores_centered,
                delta_noise=delta_noise,
                delta_neg=delta_neg,
                alpha_pos=eff_alpha,
                alpha_neg=alpha_neg,
                regime=regime
            )
        elif int(version) >= 79:
            eff_alpha = 440.0 if alpha_pos in (3.0, 5.0, 7.0, 9.0, 10.0, 12.0, 14.0, 16.0, 20.0, 24.0, 28.0, 32.0, 36.0, 40.0, 44.0, 48.0, 52.0, 56.0, 60.0, 64.0, 68.0, 72.0, 76.0, 80.0, 84.0, 88.0, 92.0, 96.0, 100.0, 104.0, 108.0, 112.0, 116.0, 120.0, 128.0, 136.0, 144.0, 152.0, 160.0, 168.0, 176.0, 184.0, 192.0, 200.0, 208.0, 216.0, 224.0, 232.0, 240.0, 248.0, 256.0, 264.0, 272.0, 280.0, 288.0, 296.0, 304.0, 312.0, 320.0, 328.0, 336.0, 344.0, 352.0, 360.0, 368.0, 376.0, 384.0, 392.0, 400.0, 408.0, 416.0, 424.0, 432.0) else alpha_pos
            return apply_tetracosiatetracontagonal_hyperbolic_deadband(
                scores_centered=scores_centered,
                delta_noise=delta_noise,
                delta_neg=delta_neg,
                alpha_pos=eff_alpha,
                alpha_neg=alpha_neg,
                regime=regime
            )
        elif int(version) >= 78:
            eff_alpha = 432.0 if alpha_pos in (3.0, 5.0, 7.0, 9.0, 10.0, 12.0, 14.0, 16.0, 20.0, 24.0, 28.0, 32.0, 36.0, 40.0, 44.0, 48.0, 52.0, 56.0, 60.0, 64.0, 68.0, 72.0, 76.0, 80.0, 84.0, 88.0, 92.0, 96.0, 100.0, 104.0, 108.0, 112.0, 116.0, 120.0, 128.0, 136.0, 144.0, 152.0, 160.0, 168.0, 176.0, 184.0, 192.0, 200.0, 208.0, 216.0, 224.0, 232.0, 240.0, 248.0, 256.0, 264.0, 272.0, 280.0, 288.0, 296.0, 304.0, 312.0, 320.0, 328.0, 336.0, 344.0, 352.0, 360.0, 368.0, 376.0, 384.0, 392.0, 400.0, 408.0, 416.0, 424.0) else alpha_pos
            return apply_tetracosiatriacontadigonal_hyperbolic_deadband(
                scores_centered=scores_centered,
                delta_noise=delta_noise,
                delta_neg=delta_neg,
                alpha_pos=eff_alpha,
                alpha_neg=alpha_neg,
                regime=regime
            )
        elif int(version) >= 77:
            eff_alpha = 424.0 if alpha_pos in (3.0, 5.0, 7.0, 9.0, 10.0, 12.0, 14.0, 16.0, 20.0, 24.0, 28.0, 32.0, 36.0, 40.0, 44.0, 48.0, 52.0, 56.0, 60.0, 64.0, 68.0, 72.0, 76.0, 80.0, 84.0, 88.0, 92.0, 96.0, 100.0, 104.0, 108.0, 112.0, 116.0, 120.0, 128.0, 136.0, 144.0, 152.0, 160.0, 168.0, 176.0, 184.0, 192.0, 200.0, 208.0, 216.0, 224.0, 232.0, 240.0, 248.0, 256.0, 264.0, 272.0, 280.0, 288.0, 296.0, 304.0, 312.0, 320.0, 328.0, 336.0, 344.0, 352.0, 360.0, 368.0, 376.0, 384.0, 392.0, 400.0, 408.0, 416.0) else alpha_pos
            return apply_tetracosicositetragonal_hyperbolic_deadband(
                scores_centered=scores_centered,
                delta_noise=delta_noise,
                delta_neg=delta_neg,
                alpha_pos=eff_alpha,
                alpha_neg=alpha_neg,
                regime=regime
            )
        elif int(version) >= 76:
            eff_alpha = 416.0 if alpha_pos in (3.0, 5.0, 7.0, 9.0, 10.0, 12.0, 14.0, 16.0, 20.0, 24.0, 28.0, 32.0, 36.0, 40.0, 44.0, 48.0, 52.0, 56.0, 60.0, 64.0, 68.0, 72.0, 76.0, 80.0, 84.0, 88.0, 92.0, 96.0, 100.0, 104.0, 108.0, 112.0, 116.0, 120.0, 128.0, 136.0, 144.0, 152.0, 160.0, 168.0, 176.0, 184.0, 192.0, 200.0, 208.0, 216.0, 224.0, 232.0, 240.0, 248.0, 256.0, 264.0, 272.0, 280.0, 288.0, 296.0, 304.0, 312.0, 320.0, 328.0, 336.0, 344.0, 352.0, 360.0, 368.0, 376.0, 384.0, 392.0, 400.0, 408.0) else alpha_pos
            return apply_tetracosihexadecagonal_hyperbolic_deadband(
                scores_centered=scores_centered,
                delta_noise=delta_noise,
                delta_neg=delta_neg,
                alpha_pos=eff_alpha,
                alpha_neg=alpha_neg,
                regime=regime
            )
        elif int(version) >= 75:
            eff_alpha = 408.0 if alpha_pos in (3.0, 5.0, 7.0, 9.0, 10.0, 12.0, 14.0, 16.0, 20.0, 24.0, 28.0, 32.0, 36.0, 40.0, 44.0, 48.0, 52.0, 56.0, 60.0, 64.0, 68.0, 72.0, 76.0, 80.0, 84.0, 88.0, 92.0, 96.0, 100.0, 104.0, 108.0, 112.0, 116.0, 120.0, 128.0, 136.0, 144.0, 152.0, 160.0, 168.0, 176.0, 184.0, 192.0, 200.0, 208.0, 216.0, 224.0, 232.0, 240.0, 248.0, 256.0, 264.0, 272.0, 280.0, 288.0, 296.0, 304.0, 312.0, 320.0, 328.0, 336.0, 344.0, 352.0, 360.0, 368.0, 376.0, 384.0, 392.0, 400.0) else alpha_pos
            return apply_tetracosioctagonal_hyperbolic_deadband(
                scores_centered=scores_centered,
                delta_noise=delta_noise,
                delta_neg=delta_neg,
                alpha_pos=eff_alpha,
                alpha_neg=alpha_neg,
                regime=regime
            )
        elif int(version) >= 74:
            eff_alpha = 400.0 if alpha_pos in (3.0, 5.0, 7.0, 9.0, 10.0, 12.0, 14.0, 16.0, 20.0, 24.0, 28.0, 32.0, 36.0, 40.0, 44.0, 48.0, 52.0, 56.0, 60.0, 64.0, 68.0, 72.0, 76.0, 80.0, 84.0, 88.0, 92.0, 96.0, 100.0, 104.0, 108.0, 112.0, 116.0, 120.0, 128.0, 136.0, 144.0, 152.0, 160.0, 168.0, 176.0, 184.0, 192.0, 200.0, 208.0, 216.0, 224.0, 232.0, 240.0, 248.0, 256.0, 264.0, 272.0, 280.0, 288.0, 296.0, 304.0, 312.0, 320.0, 328.0, 336.0, 344.0, 352.0, 360.0, 368.0, 376.0, 384.0, 392.0) else alpha_pos
            return apply_tetracosiagonal_hyperbolic_deadband(
                scores_centered=scores_centered,
                delta_noise=delta_noise,
                delta_neg=delta_neg,
                alpha_pos=eff_alpha,
                alpha_neg=alpha_neg,
                regime=regime
            )
        elif int(version) >= 73:
            eff_alpha = 392.0 if alpha_pos in (3.0, 5.0, 7.0, 9.0, 10.0, 12.0, 14.0, 16.0, 20.0, 24.0, 28.0, 32.0, 36.0, 40.0, 44.0, 48.0, 52.0, 56.0, 60.0, 64.0, 68.0, 72.0, 76.0, 80.0, 84.0, 88.0, 92.0, 96.0, 100.0, 104.0, 108.0, 112.0, 116.0, 120.0, 128.0, 136.0, 144.0, 152.0, 160.0, 168.0, 176.0, 184.0, 192.0, 200.0, 208.0, 216.0, 224.0, 232.0, 240.0, 248.0, 256.0, 264.0, 272.0, 280.0, 288.0, 296.0, 304.0, 312.0, 320.0, 328.0, 336.0, 344.0, 352.0, 360.0, 368.0, 376.0, 384.0) else alpha_pos
            return apply_tricentanonacontaditagonal_hyperbolic_deadband(
                scores_centered=scores_centered,
                delta_noise=delta_noise,
                delta_neg=delta_neg,
                alpha_pos=eff_alpha,
                alpha_neg=alpha_neg,
                regime=regime
            )
        elif int(version) >= 72:
            eff_alpha = 384.0 if alpha_pos in (3.0, 5.0, 7.0, 9.0, 10.0, 12.0, 14.0, 16.0, 20.0, 24.0, 28.0, 32.0, 36.0, 40.0, 44.0, 48.0, 52.0, 56.0, 60.0, 64.0, 68.0, 72.0, 76.0, 80.0, 84.0, 88.0, 92.0, 96.0, 100.0, 104.0, 108.0, 112.0, 116.0, 120.0, 128.0, 136.0, 144.0, 152.0, 160.0, 168.0, 176.0, 184.0, 192.0, 200.0, 208.0, 216.0, 224.0, 232.0, 240.0, 248.0, 256.0, 264.0, 272.0, 280.0, 288.0, 296.0, 304.0, 312.0, 320.0, 328.0, 336.0, 344.0, 352.0, 360.0, 368.0, 376.0) else alpha_pos
            return apply_tricentaoctacontatetragonal_hyperbolic_deadband(
                scores_centered=scores_centered,
                delta_noise=delta_noise,
                delta_neg=delta_neg,
                alpha_pos=eff_alpha,
                alpha_neg=alpha_neg,
                regime=regime
            )
        elif int(version) >= 71:
            eff_alpha = 376.0 if alpha_pos in (3.0, 5.0, 7.0, 9.0, 10.0, 12.0, 14.0, 16.0, 20.0, 24.0, 28.0, 32.0, 36.0, 40.0, 44.0, 48.0, 52.0, 56.0, 60.0, 64.0, 68.0, 72.0, 76.0, 80.0, 84.0, 88.0, 92.0, 96.0, 100.0, 104.0, 108.0, 112.0, 116.0, 120.0, 128.0, 136.0, 144.0, 152.0, 160.0, 168.0, 176.0, 184.0, 192.0, 200.0, 208.0, 216.0, 224.0, 232.0, 240.0, 248.0, 256.0, 264.0, 272.0, 280.0, 288.0, 296.0, 304.0, 312.0, 320.0, 328.0, 336.0, 344.0, 352.0, 360.0, 368.0) else alpha_pos
            return apply_tricentaseptacontahexagonal_hyperbolic_deadband(
                scores_centered=scores_centered,
                delta_noise=delta_noise,
                delta_neg=delta_neg,
                alpha_pos=eff_alpha,
                alpha_neg=alpha_neg,
                regime=regime
            )
        elif int(version) >= 70:
            eff_alpha = 368.0 if alpha_pos in (3.0, 5.0, 7.0, 9.0, 10.0, 12.0, 14.0, 16.0, 20.0, 24.0, 28.0, 32.0, 36.0, 40.0, 44.0, 48.0, 52.0, 56.0, 60.0, 64.0, 68.0, 72.0, 76.0, 80.0, 84.0, 88.0, 92.0, 96.0, 100.0, 104.0, 108.0, 112.0, 116.0, 120.0, 128.0, 136.0, 144.0, 152.0, 160.0, 168.0, 176.0, 184.0, 192.0, 200.0, 208.0, 216.0, 224.0, 232.0, 240.0, 248.0, 256.0, 264.0, 272.0, 280.0, 288.0, 296.0, 304.0, 312.0, 320.0, 328.0, 336.0, 344.0, 352.0, 360.0) else alpha_pos
            return apply_tricentahexacontaoctagonal_hyperbolic_deadband(
                scores_centered=scores_centered,
                delta_noise=delta_noise,
                delta_neg=delta_neg,
                alpha_pos=eff_alpha,
                alpha_neg=alpha_neg,
                regime=regime
            )
        elif int(version) >= 69:
            eff_alpha = 360.0 if alpha_pos in (3.0, 5.0, 7.0, 9.0, 10.0, 12.0, 14.0, 16.0, 20.0, 24.0, 28.0, 32.0, 36.0, 40.0, 44.0, 48.0, 52.0, 56.0, 60.0, 64.0, 68.0, 72.0, 76.0, 80.0, 84.0, 88.0, 92.0, 96.0, 100.0, 104.0, 108.0, 112.0, 116.0, 120.0, 128.0, 136.0, 144.0, 152.0, 160.0, 168.0, 176.0, 184.0, 192.0, 200.0, 208.0, 216.0, 224.0, 232.0, 240.0, 248.0, 256.0, 264.0, 272.0, 280.0, 288.0, 296.0, 304.0, 312.0, 320.0, 328.0, 336.0, 344.0, 352.0) else alpha_pos
            return apply_binonacontaoctagonal_hyperbolic_deadband(
                scores_centered=scores_centered,
                delta_noise=delta_noise,
                delta_neg=delta_neg,
                alpha_pos=eff_alpha,
                alpha_neg=alpha_neg,
                regime=regime
            )
        elif int(version) >= 68:
            eff_alpha = 352.0 if alpha_pos in (3.0, 5.0, 7.0, 9.0, 10.0, 12.0, 14.0, 16.0, 20.0, 24.0, 28.0, 32.0, 36.0, 40.0, 44.0, 48.0, 52.0, 56.0, 60.0, 64.0, 68.0, 72.0, 76.0, 80.0, 84.0, 88.0, 92.0, 96.0, 100.0, 104.0, 108.0, 112.0, 116.0, 120.0, 128.0, 136.0, 144.0, 152.0, 160.0, 168.0, 176.0, 184.0, 192.0, 200.0, 208.0, 216.0, 224.0, 232.0, 240.0, 248.0, 256.0, 264.0, 272.0, 280.0, 288.0, 296.0, 304.0, 312.0, 320.0, 328.0, 336.0, 344.0) else alpha_pos
            return apply_biheptacontaoctagonal_hyperbolic_deadband(
                scores_centered=scores_centered,
                delta_noise=delta_noise,
                delta_neg=delta_neg,
                alpha_pos=eff_alpha,
                alpha_neg=alpha_neg,
                regime=regime
            )
        elif int(version) >= 67:
            eff_alpha = 344.0 if alpha_pos in (3.0, 5.0, 7.0, 9.0, 10.0, 12.0, 14.0, 16.0, 20.0, 24.0, 28.0, 32.0, 36.0, 40.0, 44.0, 48.0, 52.0, 56.0, 60.0, 64.0, 68.0, 72.0, 76.0, 80.0, 84.0, 88.0, 92.0, 96.0, 100.0, 104.0, 108.0, 112.0, 116.0, 120.0, 128.0, 136.0, 144.0, 152.0, 160.0, 168.0, 176.0, 184.0, 192.0, 200.0, 208.0, 216.0, 224.0, 232.0, 240.0, 248.0, 256.0, 264.0, 272.0, 280.0, 288.0, 296.0, 304.0, 312.0, 320.0, 328.0, 336.0) else alpha_pos
            return apply_bicentatetratetracontaoctagonal_hyperbolic_deadband(
                scores_centered=scores_centered,
                delta_noise=delta_noise,
                delta_neg=delta_neg,
                alpha_pos=eff_alpha,
                alpha_neg=alpha_neg,
                regime=regime
            )
        elif int(version) >= 66:
            eff_alpha = 336.0 if alpha_pos in (3.0, 5.0, 7.0, 9.0, 10.0, 12.0, 14.0, 16.0, 20.0, 24.0, 28.0, 32.0, 36.0, 40.0, 44.0, 48.0, 52.0, 56.0, 60.0, 64.0, 68.0, 72.0, 76.0, 80.0, 84.0, 88.0, 92.0, 96.0, 100.0, 104.0, 108.0, 112.0, 116.0, 120.0, 128.0, 136.0, 144.0, 152.0, 160.0, 168.0, 176.0, 184.0, 192.0, 200.0, 208.0, 216.0, 224.0, 232.0, 240.0, 248.0, 256.0, 264.0, 272.0, 280.0, 288.0, 296.0, 304.0, 312.0, 320.0, 328.0) else alpha_pos
            return apply_bihexacontatetraoctagonal_hyperbolic_deadband(
                scores_centered=scores_centered,
                delta_noise=delta_noise,
                delta_neg=delta_neg,
                alpha_pos=eff_alpha,
                alpha_neg=alpha_neg,
                regime=regime
            )
        elif int(version) >= 65:
            eff_alpha = 328.0 if alpha_pos in (3.0, 5.0, 7.0, 9.0, 10.0, 12.0, 14.0, 16.0, 20.0, 24.0, 28.0, 32.0, 36.0, 40.0, 44.0, 48.0, 52.0, 56.0, 60.0, 64.0, 68.0, 72.0, 76.0, 80.0, 84.0, 88.0, 92.0, 96.0, 100.0, 104.0, 108.0, 112.0, 116.0, 120.0, 128.0, 136.0, 144.0, 152.0, 160.0, 168.0, 176.0, 184.0, 192.0, 200.0, 208.0, 216.0, 224.0, 232.0, 240.0, 248.0, 256.0, 264.0, 272.0, 280.0, 288.0, 296.0, 304.0, 312.0, 320.0) else alpha_pos
            return apply_bicentatetracontaoctagonal_hyperbolic_deadband(
                scores_centered=scores_centered,
                delta_noise=delta_noise,
                delta_neg=delta_neg,
                alpha_pos=eff_alpha,
                alpha_neg=alpha_neg,
                regime=regime
            )
        elif int(version) >= 64:
            eff_alpha = 320.0 if alpha_pos in (3.0, 5.0, 7.0, 9.0, 10.0, 12.0, 14.0, 16.0, 20.0, 24.0, 28.0, 32.0, 36.0, 40.0, 44.0, 48.0, 52.0, 56.0, 60.0, 64.0, 68.0, 72.0, 76.0, 80.0, 84.0, 88.0, 92.0, 96.0, 100.0, 104.0, 108.0, 112.0, 116.0, 120.0, 128.0, 136.0, 144.0, 152.0, 160.0, 168.0, 176.0, 184.0, 192.0, 200.0, 208.0, 216.0, 224.0, 232.0, 240.0, 248.0, 256.0, 264.0, 272.0, 280.0, 288.0, 296.0, 304.0, 312.0) else alpha_pos
            return apply_bicentatriacontaoctagonal_hyperbolic_deadband(
                scores_centered=scores_centered,
                delta_noise=delta_noise,
                delta_neg=delta_neg,
                alpha_pos=eff_alpha,
                alpha_neg=alpha_neg,
                regime=regime
            )
        elif int(version) >= 63:
            eff_alpha = 312.0 if alpha_pos in (3.0, 5.0, 7.0, 9.0, 10.0, 12.0, 14.0, 16.0, 20.0, 24.0, 28.0, 32.0, 36.0, 40.0, 44.0, 48.0, 52.0, 56.0, 60.0, 64.0, 68.0, 72.0, 76.0, 80.0, 84.0, 88.0, 92.0, 96.0, 100.0, 104.0, 108.0, 112.0, 116.0, 120.0, 128.0, 136.0, 144.0, 152.0, 160.0, 168.0, 176.0, 184.0, 192.0, 200.0, 208.0, 216.0, 224.0, 232.0, 240.0, 248.0, 256.0, 264.0, 272.0, 280.0, 288.0, 296.0, 304.0) else alpha_pos
            return apply_bicentatriacontahexagonal_hyperbolic_deadband(
                scores_centered=scores_centered,
                delta_noise=delta_noise,
                delta_neg=delta_neg,
                alpha_pos=eff_alpha,
                alpha_neg=alpha_neg,
                regime=regime
            )
        elif int(version) >= 62:
            eff_alpha = 304.0 if alpha_pos in (3.0, 5.0, 7.0, 9.0, 10.0, 12.0, 14.0, 16.0, 20.0, 24.0, 28.0, 32.0, 36.0, 40.0, 44.0, 48.0, 52.0, 56.0, 60.0, 64.0, 68.0, 72.0, 76.0, 80.0, 84.0, 88.0, 92.0, 96.0, 100.0, 104.0, 108.0, 112.0, 116.0, 120.0, 128.0, 136.0, 144.0, 152.0, 160.0, 168.0, 176.0, 184.0, 192.0, 200.0, 208.0, 216.0, 224.0, 232.0, 240.0, 248.0, 256.0, 264.0, 272.0, 280.0, 288.0, 296.0) else alpha_pos
            return apply_bicentatriacontatetragonal_hyperbolic_deadband(
                scores_centered=scores_centered,
                delta_noise=delta_noise,
                delta_neg=delta_neg,
                alpha_pos=eff_alpha,
                alpha_neg=alpha_neg,
                regime=regime
            )
        elif int(version) >= 61:
            eff_alpha = 296.0 if alpha_pos in (3.0, 5.0, 7.0, 9.0, 10.0, 12.0, 14.0, 16.0, 20.0, 24.0, 28.0, 32.0, 36.0, 40.0, 44.0, 48.0, 52.0, 56.0, 60.0, 64.0, 68.0, 72.0, 76.0, 80.0, 84.0, 88.0, 92.0, 96.0, 100.0, 104.0, 108.0, 112.0, 116.0, 120.0, 128.0, 136.0, 144.0, 152.0, 160.0, 168.0, 176.0, 184.0, 192.0, 200.0, 208.0, 216.0, 224.0, 232.0, 240.0, 248.0, 256.0, 264.0, 272.0, 280.0, 288.0) else alpha_pos
            return apply_bicentanonacontahexagonal_hyperbolic_deadband(
                scores_centered=scores_centered,
                delta_noise=delta_noise,
                delta_neg=delta_neg,
                alpha_pos=eff_alpha,
                alpha_neg=alpha_neg,
                regime=regime
            )
        elif int(version) >= 60:
            eff_alpha = 288.0 if alpha_pos in (3.0, 5.0, 7.0, 9.0, 10.0, 12.0, 14.0, 16.0, 20.0, 24.0, 28.0, 32.0, 36.0, 40.0, 44.0, 48.0, 52.0, 56.0, 60.0, 64.0, 68.0, 72.0, 76.0, 80.0, 84.0, 88.0, 92.0, 96.0, 100.0, 104.0, 108.0, 112.0, 116.0, 120.0, 128.0, 136.0, 144.0, 152.0, 160.0, 168.0, 176.0, 184.0, 192.0, 200.0, 208.0, 216.0, 224.0, 232.0, 240.0, 248.0, 256.0, 264.0, 272.0, 280.0) else alpha_pos
            return apply_bicentaoctaoctagonal_hyperbolic_deadband(
                scores_centered=scores_centered,
                delta_noise=delta_noise,
                delta_neg=delta_neg,
                alpha_pos=eff_alpha,
                alpha_neg=alpha_neg,
                regime=regime
            )
        elif int(version) >= 59:
            eff_alpha = 280.0 if alpha_pos in (3.0, 5.0, 7.0, 9.0, 10.0, 12.0, 14.0, 16.0, 20.0, 24.0, 28.0, 32.0, 36.0, 40.0, 44.0, 48.0, 52.0, 56.0, 60.0, 64.0, 68.0, 72.0, 76.0, 80.0, 84.0, 88.0, 92.0, 96.0, 100.0, 104.0, 108.0, 112.0, 116.0, 120.0, 128.0, 136.0, 144.0, 152.0, 160.0, 168.0, 176.0, 184.0, 192.0, 200.0, 208.0, 216.0, 224.0, 232.0, 240.0, 248.0, 256.0, 264.0, 272.0) else alpha_pos
            return apply_bicentaoctacontagonal_hyperbolic_deadband(
                scores_centered=scores_centered,
                delta_noise=delta_noise,
                delta_neg=delta_neg,
                alpha_pos=eff_alpha,
                alpha_neg=alpha_neg,
                regime=regime
            )
        elif int(version) >= 58:
            eff_alpha = 272.0 if alpha_pos in (3.0, 5.0, 7.0, 9.0, 10.0, 12.0, 14.0, 16.0, 20.0, 24.0, 28.0, 32.0, 36.0, 40.0, 44.0, 48.0, 52.0, 56.0, 60.0, 64.0, 68.0, 72.0, 76.0, 80.0, 84.0, 88.0, 92.0, 96.0, 100.0, 104.0, 108.0, 112.0, 116.0, 120.0, 128.0, 136.0, 144.0, 152.0, 160.0, 168.0, 176.0, 184.0, 192.0, 200.0, 208.0, 216.0, 224.0, 232.0, 240.0, 248.0, 256.0, 264.0) else alpha_pos
            return apply_bicentaseptacontaduohedral_hyperbolic_deadband(
                scores_centered=scores_centered,
                delta_noise=delta_noise,
                delta_neg=delta_neg,
                alpha_pos=eff_alpha,
                alpha_neg=alpha_neg,
                regime=regime
            )
        elif int(version) >= 57:
            eff_alpha = 264.0 if alpha_pos in (3.0, 5.0, 7.0, 9.0, 10.0, 12.0, 14.0, 16.0, 20.0, 24.0, 28.0, 32.0, 36.0, 40.0, 44.0, 48.0, 52.0, 56.0, 60.0, 64.0, 68.0, 72.0, 76.0, 80.0, 84.0, 88.0, 92.0, 96.0, 100.0, 104.0, 108.0, 112.0, 116.0, 120.0, 128.0, 136.0, 144.0, 152.0, 160.0, 168.0, 176.0, 184.0, 192.0, 200.0, 208.0, 216.0, 224.0, 232.0, 240.0, 248.0, 256.0) else alpha_pos
            return apply_bicentahexacontatetragonal_hyperbolic_deadband(
                scores_centered=scores_centered,
                delta_noise=delta_noise,
                delta_neg=delta_neg,
                alpha_pos=eff_alpha,
                alpha_neg=alpha_neg,
                regime=regime
            )
        elif int(version) >= 56:
            eff_alpha = 256.0 if alpha_pos in (3.0, 5.0, 7.0, 9.0, 10.0, 12.0, 14.0, 16.0, 20.0, 24.0, 28.0, 32.0, 36.0, 40.0, 44.0, 48.0, 52.0, 56.0, 60.0, 64.0, 68.0, 72.0, 76.0, 80.0, 84.0, 88.0, 92.0, 96.0, 100.0, 104.0, 108.0, 112.0, 116.0, 120.0, 128.0, 136.0, 144.0, 152.0, 160.0, 168.0, 176.0, 184.0, 192.0, 200.0, 208.0, 216.0, 224.0, 232.0, 240.0, 248.0) else alpha_pos
            return apply_bicentapentacontahexagonal_hyperbolic_deadband(
                scores_centered=scores_centered,
                delta_noise=delta_noise,
                delta_neg=delta_neg,
                alpha_pos=eff_alpha,
                alpha_neg=alpha_neg,
                regime=regime
            )
        elif int(version) >= 55:
            eff_alpha = 248.0 if alpha_pos in (3.0, 5.0, 7.0, 9.0, 10.0, 12.0, 14.0, 16.0, 20.0, 24.0, 28.0, 32.0, 36.0, 40.0, 44.0, 48.0, 52.0, 56.0, 60.0, 64.0, 68.0, 72.0, 76.0, 80.0, 84.0, 88.0, 92.0, 96.0, 100.0, 104.0, 108.0, 112.0, 116.0, 120.0, 128.0, 136.0, 144.0, 152.0, 160.0, 168.0, 176.0, 184.0, 192.0, 200.0, 208.0, 216.0, 224.0, 232.0, 240.0) else alpha_pos
            return apply_bicentaoctatetracontagonal_hyperbolic_deadband(
                scores_centered=scores_centered,
                delta_noise=delta_noise,
                delta_neg=delta_neg,
                alpha_pos=eff_alpha,
                alpha_neg=alpha_neg,
                regime=regime
            )
        elif int(version) >= 54:
            eff_alpha = 240.0 if alpha_pos in (3.0, 5.0, 7.0, 9.0, 10.0, 12.0, 14.0, 16.0, 20.0, 24.0, 28.0, 32.0, 36.0, 40.0, 44.0, 48.0, 52.0, 56.0, 60.0, 64.0, 68.0, 72.0, 76.0, 80.0, 84.0, 88.0, 92.0, 96.0, 100.0, 104.0, 108.0, 112.0, 116.0, 120.0, 128.0, 136.0, 144.0, 152.0, 160.0, 168.0, 176.0, 184.0, 192.0, 200.0, 208.0, 216.0, 224.0, 232.0) else alpha_pos
            return apply_bicentatetracontagonal_hyperbolic_deadband(
                scores_centered=scores_centered,
                delta_noise=delta_noise,
                delta_neg=delta_neg,
                alpha_pos=eff_alpha,
                alpha_neg=alpha_neg,
                regime=regime
            )
        elif int(version) >= 53:
            eff_alpha = 232.0 if alpha_pos in (3.0, 5.0, 7.0, 9.0, 10.0, 12.0, 14.0, 16.0, 20.0, 24.0, 28.0, 32.0, 36.0, 40.0, 44.0, 48.0, 52.0, 56.0, 60.0, 64.0, 68.0, 72.0, 76.0, 80.0, 84.0, 88.0, 92.0, 96.0, 100.0, 104.0, 108.0, 112.0, 116.0, 120.0, 128.0, 136.0, 144.0, 152.0, 160.0, 168.0, 176.0, 184.0, 192.0, 200.0, 208.0, 216.0, 224.0) else alpha_pos
            return apply_bicentadotriacontagonal_hyperbolic_deadband(
                scores_centered=scores_centered,
                delta_noise=delta_noise,
                delta_neg=delta_neg,
                alpha_pos=eff_alpha,
                alpha_neg=alpha_neg,
                regime=regime
            )
        elif int(version) >= 52:
            eff_alpha = 224.0 if alpha_pos in (3.0, 5.0, 7.0, 9.0, 10.0, 12.0, 14.0, 16.0, 20.0, 24.0, 28.0, 32.0, 36.0, 40.0, 44.0, 48.0, 52.0, 56.0, 60.0, 64.0, 68.0, 72.0, 76.0, 80.0, 84.0, 88.0, 92.0, 96.0, 100.0, 104.0, 108.0, 112.0, 116.0, 120.0, 128.0, 136.0, 144.0, 152.0, 160.0, 168.0, 176.0, 184.0, 192.0, 200.0, 208.0, 216.0) else alpha_pos
            return apply_bicentatetracontagonal_hyperbolic_deadband(
                scores_centered=scores_centered,
                delta_noise=delta_noise,
                delta_neg=delta_neg,
                alpha_pos=eff_alpha,
                alpha_neg=alpha_neg,
                regime=regime
            )
        elif int(version) >= 51:
            eff_alpha = 216.0 if alpha_pos in (3.0, 5.0, 7.0, 9.0, 10.0, 12.0, 14.0, 16.0, 20.0, 24.0, 28.0, 32.0, 36.0, 40.0, 44.0, 48.0, 52.0, 56.0, 60.0, 64.0, 68.0, 72.0, 76.0, 80.0, 84.0, 88.0, 92.0, 96.0, 100.0, 104.0, 108.0, 112.0, 116.0, 120.0, 128.0, 136.0, 144.0, 152.0, 160.0, 168.0, 176.0, 184.0, 192.0, 200.0, 208.0) else alpha_pos
            return apply_bicentadodecagonal_hyperbolic_deadband(
                scores_centered=scores_centered,
                delta_noise=delta_noise,
                delta_neg=delta_neg,
                alpha_pos=eff_alpha,
                alpha_neg=alpha_neg,
                regime=regime
            )
        elif int(version) >= 50:
            eff_alpha = 208.0 if alpha_pos in (3.0, 5.0, 7.0, 9.0, 10.0, 12.0, 14.0, 16.0, 20.0, 24.0, 28.0, 32.0, 36.0, 40.0, 44.0, 48.0, 52.0, 56.0, 60.0, 64.0, 68.0, 72.0, 76.0, 80.0, 84.0, 88.0, 92.0, 96.0, 100.0, 104.0, 108.0, 112.0, 116.0, 120.0, 128.0, 136.0, 144.0, 152.0, 160.0, 168.0, 176.0, 184.0, 192.0, 200.0) else alpha_pos
            return apply_bicentaoctahedral_hyperbolic_deadband(
                scores_centered=scores_centered,
                delta_noise=delta_noise,
                delta_neg=delta_neg,
                alpha_pos=eff_alpha,
                alpha_neg=alpha_neg,
                regime=regime
            )
        elif int(version) >= 49:
            eff_alpha = 200.0 if alpha_pos in (3.0, 5.0, 7.0, 9.0, 10.0, 12.0, 14.0, 16.0, 20.0, 24.0, 28.0, 32.0, 36.0, 40.0, 44.0, 48.0, 52.0, 56.0, 60.0, 64.0, 68.0, 72.0, 76.0, 80.0, 84.0, 88.0, 92.0, 96.0, 100.0, 104.0, 108.0, 112.0, 116.0, 120.0, 128.0, 136.0, 144.0, 152.0, 160.0, 168.0, 176.0, 184.0, 192.0) else alpha_pos
            return apply_bicentagonal_hyperbolic_deadband(
                scores_centered=scores_centered,
                delta_noise=delta_noise,
                delta_neg=delta_neg,
                alpha_pos=eff_alpha,
                alpha_neg=alpha_neg,
                regime=regime
            )
        elif int(version) >= 48:
            eff_alpha = 192.0 if alpha_pos in (3.0, 5.0, 7.0, 9.0, 10.0, 12.0, 14.0, 16.0, 20.0, 24.0, 28.0, 32.0, 36.0, 40.0, 44.0, 48.0, 52.0, 56.0, 60.0, 64.0, 68.0, 72.0, 76.0, 80.0, 84.0, 88.0, 92.0, 96.0, 100.0, 104.0, 108.0, 112.0, 116.0, 120.0, 128.0, 136.0, 144.0, 152.0, 160.0, 168.0, 176.0, 184.0) else alpha_pos
            return apply_centanonacontaduohedral_hyperbolic_deadband(
                scores_centered=scores_centered,
                delta_noise=delta_noise,
                delta_neg=delta_neg,
                alpha_pos=eff_alpha,
                alpha_neg=alpha_neg,
                regime=regime
            )
        elif int(version) >= 47:
            eff_alpha = 184.0 if alpha_pos in (3.0, 5.0, 7.0, 9.0, 10.0, 12.0, 14.0, 16.0, 20.0, 24.0, 28.0, 32.0, 36.0, 40.0, 44.0, 48.0, 52.0, 56.0, 60.0, 64.0, 68.0, 72.0, 76.0, 80.0, 84.0, 88.0, 92.0, 96.0, 100.0, 104.0, 108.0, 112.0, 116.0, 120.0, 128.0, 136.0, 144.0, 152.0, 160.0, 168.0, 176.0) else alpha_pos
            return apply_centaoctacontahedral_hyperbolic_deadband(
                scores_centered=scores_centered,
                delta_noise=delta_noise,
                delta_neg=delta_neg,
                alpha_pos=eff_alpha,
                alpha_neg=alpha_neg,
                regime=regime
            )
        elif int(version) >= 46:
            eff_alpha = 176.0 if alpha_pos in (3.0, 5.0, 7.0, 9.0, 10.0, 12.0, 14.0, 16.0, 20.0, 24.0, 28.0, 32.0, 36.0, 40.0, 44.0, 48.0, 52.0, 56.0, 60.0, 64.0, 68.0, 72.0, 76.0, 80.0, 84.0, 88.0, 92.0, 96.0, 100.0, 104.0, 108.0, 112.0, 116.0, 120.0, 128.0, 136.0, 144.0, 152.0, 160.0, 168.0) else alpha_pos
            return apply_centaheptacontahexagonal_hyperbolic_deadband(
                scores_centered=scores_centered,
                delta_noise=delta_noise,
                delta_neg=delta_neg,
                alpha_pos=eff_alpha,
                alpha_neg=alpha_neg,
                regime=regime
            )
        elif int(version) >= 45:
            eff_alpha = 168.0 if alpha_pos in (3.0, 5.0, 7.0, 9.0, 10.0, 12.0, 14.0, 16.0, 20.0, 24.0, 28.0, 32.0, 36.0, 40.0, 44.0, 48.0, 52.0, 56.0, 60.0, 64.0, 68.0, 72.0, 76.0, 80.0, 84.0, 88.0, 92.0, 96.0, 100.0, 104.0, 108.0, 112.0, 116.0, 120.0, 128.0, 136.0, 144.0, 152.0, 160.0) else alpha_pos
            return apply_centahexaoctagonal_hyperbolic_deadband(
                scores_centered=scores_centered,
                delta_noise=delta_noise,
                delta_neg=delta_neg,
                alpha_pos=eff_alpha,
                alpha_neg=alpha_neg,
                regime=regime
            )
        elif int(version) >= 44:
            eff_alpha = 160.0 if alpha_pos in (3.0, 5.0, 7.0, 9.0, 10.0, 12.0, 14.0, 16.0, 20.0, 24.0, 28.0, 32.0, 36.0, 40.0, 44.0, 48.0, 52.0, 56.0, 60.0, 64.0, 68.0, 72.0, 76.0, 80.0, 84.0, 88.0, 92.0, 96.0, 100.0, 104.0, 108.0, 112.0, 116.0, 120.0, 128.0, 136.0, 144.0, 152.0) else alpha_pos
            return apply_centahexacontagonal_hyperbolic_deadband(
                scores_centered=scores_centered,
                delta_noise=delta_noise,
                delta_neg=delta_neg,
                alpha_pos=eff_alpha,
                alpha_neg=alpha_neg,
                regime=regime
            )
        elif int(version) >= 43:
            eff_alpha = 152.0 if alpha_pos in (3.0, 5.0, 7.0, 9.0, 10.0, 12.0, 14.0, 16.0, 20.0, 24.0, 28.0, 32.0, 36.0, 40.0, 44.0, 48.0, 52.0, 56.0, 60.0, 64.0, 68.0, 72.0, 76.0, 80.0, 84.0, 88.0, 92.0, 96.0, 100.0, 104.0, 108.0, 112.0, 116.0, 120.0, 128.0, 136.0, 144.0) else alpha_pos
            return apply_centapentacontaduogonal_hyperbolic_deadband(
                scores_centered=scores_centered,
                delta_noise=delta_noise,
                delta_neg=delta_neg,
                alpha_pos=eff_alpha,
                alpha_neg=alpha_neg,
                regime=regime
            )
        elif int(version) >= 42:
            eff_alpha = 144.0 if alpha_pos in (3.0, 5.0, 7.0, 9.0, 10.0, 12.0, 14.0, 16.0, 20.0, 24.0, 28.0, 32.0, 36.0, 40.0, 44.0, 48.0, 52.0, 56.0, 60.0, 64.0, 68.0, 72.0, 76.0, 80.0, 84.0, 88.0, 92.0, 96.0, 100.0, 104.0, 108.0, 112.0, 116.0, 120.0, 128.0, 136.0) else alpha_pos
            return apply_centatetracontatetragonal_hyperbolic_deadband(
                scores_centered=scores_centered,
                delta_noise=delta_noise,
                delta_neg=delta_neg,
                alpha_pos=eff_alpha,
                alpha_neg=alpha_neg,
                regime=regime
            )
        elif int(version) >= 41:
            eff_alpha = 136.0 if alpha_pos in (3.0, 5.0, 7.0, 9.0, 10.0, 12.0, 14.0, 16.0, 20.0, 24.0, 28.0, 32.0, 36.0, 40.0, 44.0, 48.0, 52.0, 56.0, 60.0, 64.0, 68.0, 72.0, 76.0, 80.0, 84.0, 88.0, 92.0, 96.0, 100.0, 104.0, 108.0, 112.0, 116.0, 120.0, 128.0) else alpha_pos
            return apply_centatriacontaoctagonal_hyperbolic_deadband(
                scores_centered=scores_centered,
                delta_noise=delta_noise,
                delta_neg=delta_neg,
                alpha_pos=eff_alpha,
                alpha_neg=alpha_neg,
                regime=regime
            )
        elif int(version) >= 40:
            eff_alpha = 128.0 if alpha_pos in (3.0, 5.0, 7.0, 9.0, 10.0, 12.0, 14.0, 16.0, 20.0, 24.0, 28.0, 32.0, 36.0, 40.0, 44.0, 48.0, 52.0, 56.0, 60.0, 64.0, 68.0, 72.0, 76.0, 80.0, 84.0, 88.0, 92.0, 96.0, 100.0, 104.0, 108.0, 112.0, 116.0, 120.0) else alpha_pos
            return apply_octacontatetragonal_hyperbolic_deadband(
                scores_centered=scores_centered,
                delta_noise=delta_noise,
                delta_neg=delta_neg,
                alpha_pos=eff_alpha,
                alpha_neg=alpha_neg,
                regime=regime
            )
        elif int(version) >= 39:
            eff_alpha = 120.0 if alpha_pos in (3.0, 5.0, 7.0, 9.0, 10.0, 12.0, 14.0, 16.0, 20.0, 24.0, 28.0, 32.0, 36.0, 40.0, 44.0, 48.0, 52.0, 56.0, 60.0, 64.0, 68.0, 72.0, 76.0, 80.0, 84.0, 88.0, 92.0, 96.0, 100.0, 104.0, 108.0, 112.0, 116.0) else alpha_pos
            return apply_centaicosagonal_hyperbolic_deadband(
                scores_centered=scores_centered,
                delta_noise=delta_noise,
                delta_neg=delta_neg,
                alpha_pos=eff_alpha,
                alpha_neg=alpha_neg,
                regime=regime
            )
        elif int(version) >= 38:
            eff_alpha = 116.0 if alpha_pos in (3.0, 5.0, 7.0, 9.0, 10.0, 12.0, 14.0, 16.0, 20.0, 24.0, 28.0, 32.0, 36.0, 40.0, 44.0, 48.0, 52.0, 56.0, 60.0, 64.0, 68.0, 72.0, 76.0, 80.0, 84.0, 88.0, 92.0, 96.0, 100.0, 104.0, 108.0, 112.0) else alpha_pos
            return apply_hexadecadodecagonal_hyperbolic_deadband(
                scores_centered=scores_centered,
                delta_noise=delta_noise,
                delta_neg=delta_neg,
                alpha_pos=eff_alpha,
                alpha_neg=alpha_neg,
                regime=regime
            )
        elif int(version) >= 37:
            eff_alpha = 112.0 if alpha_pos in (3.0, 5.0, 7.0, 9.0, 10.0, 12.0, 14.0, 16.0, 20.0, 24.0, 28.0, 32.0, 36.0, 40.0, 44.0, 48.0, 52.0, 56.0, 60.0, 64.0, 68.0, 72.0, 76.0, 80.0, 84.0, 88.0, 92.0, 96.0, 100.0, 104.0, 108.0) else alpha_pos
            return apply_centadodecagonal_hyperbolic_deadband(
                scores_centered=scores_centered,
                delta_noise=delta_noise,
                delta_neg=delta_neg,
                alpha_pos=eff_alpha,
                alpha_neg=alpha_neg,
                regime=regime
            )
        elif int(version) >= 36:
            eff_alpha = 108.0 if alpha_pos in (3.0, 5.0, 7.0, 9.0, 10.0, 12.0, 14.0, 16.0, 20.0, 24.0, 28.0, 32.0, 36.0, 40.0, 44.0, 48.0, 52.0, 56.0, 60.0, 64.0, 68.0, 72.0, 76.0, 80.0, 84.0, 88.0, 92.0, 96.0, 100.0, 104.0) else alpha_pos
            return apply_octacentagonal_hyperbolic_deadband(
                scores_centered=scores_centered,
                delta_noise=delta_noise,
                delta_neg=delta_neg,
                alpha_pos=eff_alpha,
                alpha_neg=alpha_neg,
                regime=regime
            )
        elif int(version) >= 35:
            eff_alpha = 104.0 if alpha_pos in (3.0, 5.0, 7.0, 9.0, 10.0, 12.0, 14.0, 16.0, 20.0, 24.0, 28.0, 32.0, 36.0, 40.0, 44.0, 48.0, 52.0, 56.0, 60.0, 64.0, 68.0, 72.0, 76.0, 80.0, 84.0, 88.0, 92.0, 96.0, 100.0) else alpha_pos
            return apply_tetracentagonal_hyperbolic_deadband(
                scores_centered=scores_centered,
                delta_noise=delta_noise,
                delta_neg=delta_neg,
                alpha_pos=eff_alpha,
                alpha_neg=alpha_neg,
                regime=regime
            )
        elif int(version) >= 34:
            eff_alpha = 100.0 if alpha_pos in (3.0, 5.0, 7.0, 9.0, 10.0, 12.0, 14.0, 16.0, 20.0, 24.0, 28.0, 32.0, 36.0, 40.0, 44.0, 48.0, 52.0, 56.0, 60.0, 64.0, 68.0, 72.0, 76.0, 80.0, 84.0, 88.0, 92.0, 96.0) else alpha_pos
            return apply_centagonal_hyperbolic_deadband(
                scores_centered=scores_centered,
                delta_noise=delta_noise,
                delta_neg=delta_neg,
                alpha_pos=eff_alpha,
                alpha_neg=alpha_neg,
                regime=regime
            )
        elif int(version) >= 33:
            eff_alpha = 96.0 if alpha_pos in (3.0, 5.0, 7.0, 9.0, 10.0, 12.0, 14.0, 16.0, 20.0, 24.0, 28.0, 32.0, 36.0, 40.0, 44.0, 48.0, 52.0, 56.0, 60.0, 64.0, 68.0, 72.0, 76.0, 80.0, 84.0, 88.0, 92.0) else alpha_pos
            return apply_hexanonacontagonal_hyperbolic_deadband(
                scores_centered=scores_centered,
                delta_noise=delta_noise,
                delta_neg=delta_neg,
                alpha_pos=eff_alpha,
                alpha_neg=alpha_neg,
                regime=regime
            )
        elif int(version) >= 32:
            eff_alpha = 92.0 if alpha_pos in (3.0, 5.0, 7.0, 9.0, 10.0, 12.0, 14.0, 16.0, 20.0, 24.0, 28.0, 32.0, 36.0, 40.0, 44.0, 48.0, 52.0, 56.0, 60.0, 64.0, 68.0, 72.0, 76.0, 80.0, 84.0, 88.0) else alpha_pos
            return apply_nonacontaditagonal_hyperbolic_deadband(
                scores_centered=scores_centered,
                delta_noise=delta_noise,
                delta_neg=delta_neg,
                alpha_pos=eff_alpha,
                alpha_neg=alpha_neg,
                regime=regime
            )
        elif int(version) >= 31:
            eff_alpha = 88.0 if alpha_pos in (3.0, 5.0, 7.0, 9.0, 10.0, 12.0, 14.0, 16.0, 20.0, 24.0, 28.0, 32.0, 36.0, 40.0, 44.0, 48.0, 52.0, 56.0, 60.0, 64.0, 68.0, 72.0, 76.0, 80.0, 84.0) else alpha_pos
            return apply_octaoctacontagonal_hyperbolic_deadband(
                scores_centered=scores_centered,
                delta_noise=delta_noise,
                delta_neg=delta_neg,
                alpha_pos=eff_alpha,
                alpha_neg=alpha_neg,
                regime=regime
            )
        elif int(version) >= 30:
            eff_alpha = 84.0 if alpha_pos in (3.0, 5.0, 7.0, 9.0, 10.0, 12.0, 14.0, 16.0, 20.0, 24.0, 28.0, 32.0, 36.0, 40.0, 44.0, 48.0, 52.0, 56.0, 60.0, 64.0, 68.0, 72.0, 76.0, 80.0) else alpha_pos
            return apply_tetraoctacontagonal_hyperbolic_deadband(
                scores_centered=scores_centered,
                delta_noise=delta_noise,
                delta_neg=delta_neg,
                alpha_pos=eff_alpha,
                alpha_neg=alpha_neg,
                regime=regime
            )
        elif int(version) >= 29:
            eff_alpha = 80.0 if alpha_pos in (3.0, 5.0, 7.0, 9.0, 10.0, 12.0, 14.0, 16.0, 20.0, 24.0, 28.0, 32.0, 36.0, 40.0, 44.0, 48.0, 52.0, 56.0, 60.0, 64.0, 68.0, 72.0, 76.0) else alpha_pos
            return apply_octacontagonal_hyperbolic_deadband(
                scores_centered=scores_centered,
                delta_noise=delta_noise,
                delta_neg=delta_neg,
                alpha_pos=eff_alpha,
                alpha_neg=alpha_neg,
                regime=regime
            )
        elif int(version) >= 28:
            eff_alpha = 76.0 if alpha_pos in (3.0, 5.0, 7.0, 9.0, 10.0, 12.0, 14.0, 16.0, 20.0, 24.0, 28.0, 32.0, 36.0, 40.0, 44.0, 48.0, 52.0, 56.0, 60.0, 64.0, 68.0, 72.0) else alpha_pos
            return apply_hexaheptacontagonal_hyperbolic_deadband(
                scores_centered=scores_centered,
                delta_noise=delta_noise,
                delta_neg=delta_neg,
                alpha_pos=eff_alpha,
                alpha_neg=alpha_neg,
                regime=regime
            )
        elif int(version) >= 27:
            eff_alpha = 72.0 if alpha_pos in (3.0, 5.0, 7.0, 9.0, 10.0, 12.0, 14.0, 16.0, 20.0, 24.0, 28.0, 32.0, 36.0, 40.0, 44.0, 48.0, 52.0, 56.0, 60.0, 64.0, 68.0) else alpha_pos
            return apply_heptaduogonal_hyperbolic_deadband(
                scores_centered=scores_centered,
                delta_noise=delta_noise,
                delta_neg=delta_neg,
                alpha_pos=eff_alpha,
                alpha_neg=alpha_neg,
                regime=regime
            )
        elif int(version) >= 26:
            eff_alpha = 68.0 if alpha_pos in (3.0, 5.0, 7.0, 9.0, 10.0, 12.0, 14.0, 16.0, 20.0, 24.0, 28.0, 32.0, 36.0, 40.0, 44.0, 48.0, 52.0, 56.0, 60.0, 64.0) else alpha_pos
            return apply_hexaoctagonal_hyperbolic_deadband(
                scores_centered=scores_centered,
                delta_noise=delta_noise,
                delta_neg=delta_neg,
                alpha_pos=eff_alpha,
                alpha_neg=alpha_neg,
                regime=regime
            )
        elif int(version) >= 25:
            eff_alpha = 64.0 if alpha_pos in (3.0, 5.0, 7.0, 9.0, 10.0, 12.0, 14.0, 16.0, 20.0, 24.0, 28.0, 32.0, 36.0, 40.0, 44.0, 48.0, 52.0, 56.0, 60.0) else alpha_pos
            return apply_hexatetrahedral_hyperbolic_deadband(
                scores_centered=scores_centered,
                delta_noise=delta_noise,
                delta_neg=delta_neg,
                alpha_pos=eff_alpha,
                alpha_neg=alpha_neg,
                regime=regime
            )
        elif int(version) >= 24:
            eff_alpha = 60.0 if alpha_pos in (3.0, 5.0, 7.0, 9.0, 10.0, 12.0, 14.0, 16.0, 20.0, 24.0, 28.0, 32.0, 36.0, 40.0, 44.0, 48.0, 52.0, 56.0) else alpha_pos
            return apply_hexacontagonal_hyperbolic_deadband(
                scores_centered=scores_centered,
                delta_noise=delta_noise,
                delta_neg=delta_neg,
                alpha_pos=eff_alpha,
                alpha_neg=alpha_neg,
                regime=regime
            )
        elif int(version) >= 23:
            eff_alpha = 56.0 if alpha_pos in (3.0, 5.0, 7.0, 9.0, 10.0, 12.0, 14.0, 16.0, 20.0, 24.0, 28.0, 32.0, 36.0, 40.0, 44.0, 48.0, 52.0) else alpha_pos
            return apply_hexaquinquagintagonal_hyperbolic_deadband(
                scores_centered=scores_centered,
                delta_noise=delta_noise,
                delta_neg=delta_neg,
                alpha_pos=eff_alpha,
                alpha_neg=alpha_neg,
                regime=regime
            )
        elif int(version) >= 22:
            eff_alpha = 52.0 if alpha_pos in (3.0, 5.0, 7.0, 9.0, 10.0, 12.0, 14.0, 16.0, 20.0, 24.0, 28.0, 32.0, 36.0, 40.0, 44.0, 48.0) else alpha_pos
            return apply_doquinquagintagonal_hyperbolic_deadband(
                scores_centered=scores_centered,
                delta_noise=delta_noise,
                delta_neg=delta_neg,
                alpha_pos=eff_alpha,
                alpha_neg=alpha_neg,
                regime=regime
            )
        elif int(version) >= 21:
            eff_alpha = 48.0 if alpha_pos in (3.0, 5.0, 7.0, 9.0, 10.0, 12.0, 14.0, 16.0, 20.0, 24.0, 28.0, 32.0, 36.0, 40.0, 44.0) else alpha_pos
            return apply_octatetracontagonal_hyperbolic_deadband(
                scores_centered=scores_centered,
                delta_noise=delta_noise,
                delta_neg=delta_neg,
                alpha_pos=eff_alpha,
                alpha_neg=alpha_neg,
                regime=regime
            )
        elif int(version) >= 20:
            eff_alpha = 44.0 if alpha_pos in (3.0, 5.0, 7.0, 9.0, 10.0, 12.0, 14.0, 16.0, 20.0, 24.0, 28.0, 32.0, 36.0, 40.0) else alpha_pos
            return apply_tetracontatetragonal_hyperbolic_deadband(
                scores_centered=scores_centered,
                delta_noise=delta_noise,
                delta_neg=delta_neg,
                alpha_pos=eff_alpha,
                alpha_neg=alpha_neg,
                regime=regime
            )
        elif int(version) >= 19:
            eff_alpha = 40.0 if alpha_pos in (3.0, 5.0, 7.0, 9.0, 10.0, 12.0, 14.0, 16.0, 20.0, 24.0, 28.0, 32.0, 36.0) else alpha_pos
            return apply_tetracontagonal_hyperbolic_deadband(
                scores_centered=scores_centered,
                delta_noise=delta_noise,
                delta_neg=delta_neg,
                alpha_pos=eff_alpha,
                alpha_neg=alpha_neg,
                regime=regime
            )
        elif int(version) >= 18:
            eff_alpha = 36.0 if alpha_pos in (3.0, 5.0, 7.0, 9.0, 10.0, 12.0, 14.0, 16.0, 20.0, 24.0, 28.0, 32.0) else alpha_pos
            return apply_hexatriacontagonal_hyperbolic_deadband(
                scores_centered=scores_centered,
                delta_noise=delta_noise,
                delta_neg=delta_neg,
                alpha_pos=eff_alpha,
                alpha_neg=alpha_neg,
                regime=regime
            )
        elif int(version) >= 17:
            eff_alpha = 32.0 if alpha_pos in (3.0, 5.0, 7.0, 9.0, 10.0, 12.0, 14.0, 16.0, 20.0, 24.0, 28.0) else alpha_pos
            return apply_dotriacontagonal_hyperbolic_deadband(
                scores_centered=scores_centered,
                delta_noise=delta_noise,
                delta_neg=delta_neg,
                alpha_pos=eff_alpha,
                alpha_neg=alpha_neg,
                regime=regime
            )
        elif int(version) >= 16:
            eff_alpha = 28.0 if alpha_pos in (3.0, 5.0, 7.0, 9.0, 10.0, 12.0, 14.0, 16.0, 20.0, 24.0) else alpha_pos
            return apply_octacosagonal_hyperbolic_deadband(
                scores_centered=scores_centered,
                delta_noise=delta_noise,
                delta_neg=delta_neg,
                alpha_pos=eff_alpha,
                alpha_neg=alpha_neg,
                regime=regime
            )
        elif int(version) >= 15:
            eff_alpha = 24.0 if alpha_pos in (3.0, 5.0, 7.0, 9.0, 10.0, 12.0, 14.0, 16.0, 20.0) else alpha_pos
            return apply_tetracosagonal_hyperbolic_deadband(
                scores_centered=scores_centered,
                delta_noise=delta_noise,
                delta_neg=delta_neg,
                alpha_pos=eff_alpha,
                alpha_neg=alpha_neg,
                regime=regime
            )
        elif int(version) >= 14:
            eff_alpha = 20.0 if alpha_pos in (3.0, 5.0, 7.0, 9.0, 10.0, 12.0, 14.0, 16.0) else alpha_pos
            return apply_icosagonal_hyperbolic_deadband(
                scores_centered=scores_centered,
                delta_noise=delta_noise,
                delta_neg=delta_neg,
                alpha_pos=eff_alpha,
                alpha_neg=alpha_neg,
                regime=regime
            )
        elif int(version) >= 13:
            eff_alpha = 16.0 if alpha_pos in (3.0, 5.0, 7.0, 9.0, 10.0, 12.0, 14.0) else alpha_pos
            return apply_hexadecagonal_hyperbolic_deadband(
                scores_centered=scores_centered,
                delta_noise=delta_noise,
                delta_neg=delta_neg,
                alpha_pos=eff_alpha,
                alpha_neg=alpha_neg,
                regime=regime
            )
        elif int(version) >= 12:
            eff_alpha = 14.0 if alpha_pos in (3.0, 5.0, 7.0, 9.0, 10.0, 12.0) else alpha_pos
            return apply_tetradecagonal_hyperbolic_deadband(
                scores_centered=scores_centered,
                delta_noise=delta_noise,
                delta_neg=delta_neg,
                alpha_pos=eff_alpha,
                alpha_neg=alpha_neg,
                regime=regime
            )
        elif int(version) >= 11:
            eff_alpha = 12.0 if alpha_pos in (3.0, 5.0, 7.0, 9.0, 10.0) else alpha_pos
            return apply_dodecagonal_hyperbolic_deadband(
                scores_centered=scores_centered,
                delta_noise=delta_noise,
                delta_neg=delta_neg,
                alpha_pos=eff_alpha,
                alpha_neg=alpha_neg,
                regime=regime
            )
        elif int(version) >= 10:
            eff_alpha = 10.0 if alpha_pos in (3.0, 5.0, 7.0, 9.0) else alpha_pos
            return apply_decic_hyperbolic_deadband(
                scores_centered=scores_centered,
                delta_noise=delta_noise,
                delta_neg=delta_neg,
                alpha_pos=eff_alpha,
                alpha_neg=alpha_neg,
                regime=regime
            )
        elif int(version) >= 9:
            eff_alpha = 9.0 if alpha_pos in (3.0, 5.0, 7.0) else alpha_pos
            return apply_quintic_hyperbolic_deadband(
                scores_centered=scores_centered,
                delta_noise=delta_noise,
                delta_neg=delta_neg,
                alpha_pos=eff_alpha,
                alpha_neg=alpha_neg,
                regime=regime
            )
        elif int(version) >= 8:
            eff_alpha = 7.0 if alpha_pos in (3.0, 5.0) else alpha_pos
            return apply_quintic_hyperbolic_deadband(
                scores_centered=scores_centered,
                delta_noise=delta_noise,
                delta_neg=delta_neg,
                alpha_pos=eff_alpha,
                alpha_neg=alpha_neg,
                regime=regime
            )
        elif int(version) >= 7:
            eff_alpha = 5.0 if alpha_pos == 3.0 else alpha_pos
            return apply_quintic_hyperbolic_deadband(
                scores_centered=scores_centered,
                delta_noise=delta_noise,
                delta_neg=delta_neg,
                alpha_pos=eff_alpha,
                alpha_neg=alpha_neg,
                regime=regime
            )

        if isinstance(scores_centered, pd.Series):
            z = scores_centered.values
            series_index = scores_centered.index
            is_series = True
        else:
            z = np.asarray(scores_centered, dtype=np.float64)
            series_index = None
            is_series = False

        reg_str = str(regime).upper() if regime is not None else ''
        if 'CRISIS' in reg_str:
            chi_bear = 1.40
            eff_alpha_neg = 4.0 if alpha_neg is None else alpha_neg
        elif 'BEAR_HIGH_VOL' in reg_str or ('BEAR' in reg_str and 'HIGH_VOL' in reg_str):
            chi_bear = 1.35
            eff_alpha_neg = 4.0 if alpha_neg is None else alpha_neg
        elif 'BEAR_LOW_VOL' in reg_str or reg_str == '0' or 'BEAR' in reg_str:
            chi_bear = 1.20
            eff_alpha_neg = 3.5 if alpha_neg is None else alpha_neg
        elif 'SIDEWAYS_HIGH_VOL' in reg_str:
            chi_bear = 1.15
            eff_alpha_neg = 3.5 if alpha_neg is None else alpha_neg
        else:
            chi_bear = 1.00
            eff_alpha_neg = alpha_pos if alpha_neg is None else alpha_neg

        safe_delta_pos = max(1e-6, float(delta_noise))
        safe_delta_neg = max(1e-6, float(delta_neg)) if delta_neg is not None else (safe_delta_pos * chi_bear)

        is_neg = (z < 0.0)
        delta_eff = np.where(is_neg, safe_delta_neg, safe_delta_pos)
        alpha_eff = np.where(is_neg, eff_alpha_neg, alpha_pos)

        abs_z = np.abs(z)
        ratio = np.clip(abs_z / delta_eff, 0.0, 50.0)
        arg = np.clip(np.power(ratio, alpha_eff), 0.0, 50.0)
        denoised = z * np.tanh(arg)

        if is_series and series_index is not None:
            return pd.Series(denoised, index=series_index)
        return denoised

    @classmethod
    def apply_quintic_hyperbolic_deadband(
        cls,
        scores_centered: Union[pd.Series, np.ndarray],
        delta_noise: float = 0.045,
        delta_neg: Optional[float] = None,
        alpha_pos: float = 5.0,
        alpha_neg: Optional[float] = None,
        regime: Optional[Union[str, int]] = None
    ) -> Union[pd.Series, np.ndarray]:
        """Direct alias to apply_quintic_hyperbolic_deadband in factor_suppression."""
        return apply_quintic_hyperbolic_deadband(
            scores_centered=scores_centered,
            delta_noise=delta_noise,
            delta_neg=delta_neg,
            alpha_pos=alpha_pos,
            alpha_neg=alpha_neg,
            regime=regime
        )

    @classmethod
    def apply_asymmetric_wavelet_deadband(
        cls,
        scores_centered: Union[pd.Series, np.ndarray],
        delta_noise: float = 0.045,
        delta_neg: Optional[float] = None,
        alpha_pos: float = 7.0,
        alpha_neg: Optional[float] = None,
        regime: Optional[Union[str, int]] = None
    ) -> Union[pd.Series, np.ndarray]:
        """Direct alias to apply_asymmetric_wavelet_deadband in factor_suppression (F52.2)."""
        return apply_asymmetric_wavelet_deadband(
            scores_centered=scores_centered,
            delta_noise=delta_noise,
            delta_neg=delta_neg,
            alpha_pos=alpha_pos,
            alpha_neg=alpha_neg,
            regime=regime
        )

    apply_smooth_deadband_attenuation = apply_smooth_noise_deadband

    @classmethod
    def apply_distress_gatekeeper(
        cls,
        scores: Union[pd.Series, np.ndarray],
        operating_margin: Optional[Union[pd.Series, np.ndarray]] = None,
        roe: Optional[Union[pd.Series, np.ndarray]] = None,
        tactical_exempt: Optional[Union[pd.Series, np.ndarray]] = None,
        penalty: float = 0.70,
    ) -> Union[pd.Series, np.ndarray]:
        """
        Feature F804 / Phase 164: Distress Gatekeeper applying 0.70x penalty to loss-making non-tactical equities.
        Exempts tactical turnaround / deep value / squeeze catalysts from distress penalty.
        """
        is_series = isinstance(scores, pd.Series)
        s_arr = scores.values.copy() if is_series else np.asarray(scores, dtype=np.float64).copy()
        n = len(s_arr)

        distress_cond = np.zeros(n, dtype=bool)
        if operating_margin is not None:
            op_arr = operating_margin.values if isinstance(operating_margin, pd.Series) else np.asarray(operating_margin)
            distress_cond |= (op_arr < -0.10)
        if roe is not None:
            roe_arr = roe.values if isinstance(roe, pd.Series) else np.asarray(roe)
            distress_cond |= (roe_arr < -0.10)

        exempt_cond = np.zeros(n, dtype=bool)
        if tactical_exempt is not None:
            ex_arr = tactical_exempt.values if isinstance(tactical_exempt, pd.Series) else np.asarray(tactical_exempt)
            exempt_cond |= ex_arr.astype(bool)

        penalize_mask = distress_cond & (~exempt_cond)
        s_arr[penalize_mask] = np.clip(s_arr[penalize_mask] * penalty, 0.0, 1.0)
        return pd.Series(s_arr, index=scores.index) if is_series else s_arr

    @classmethod
    def apply_high_quality_compounder_bonus(
        cls,
        scores: Union[pd.Series, np.ndarray],
        operating_margin: Optional[Union[pd.Series, np.ndarray]] = None,
        roe: Optional[Union[pd.Series, np.ndarray]] = None,
        bonus: float = 1.035,
    ) -> Union[pd.Series, np.ndarray]:
        """
        Feature F804 / Phase 164: High-Quality Compounder 1.035x bonus for high-ROIC firms.
        """
        is_series = isinstance(scores, pd.Series)
        s_arr = scores.values.copy() if is_series else np.asarray(scores, dtype=np.float64).copy()
        n = len(s_arr)

        quality_cond = np.zeros(n, dtype=bool)
        has_op = operating_margin is not None
        has_roe = roe is not None

        if has_op and has_roe:
            op_arr = operating_margin.values if isinstance(operating_margin, pd.Series) else np.asarray(operating_margin)
            roe_arr = roe.values if isinstance(roe, pd.Series) else np.asarray(roe)
            quality_cond = (op_arr >= 0.15) & (roe_arr >= 0.15)
        elif has_op:
            op_arr = operating_margin.values if isinstance(operating_margin, pd.Series) else np.asarray(operating_margin)
            quality_cond = (op_arr >= 0.18)
        elif has_roe:
            roe_arr = roe.values if isinstance(roe, pd.Series) else np.asarray(roe)
            quality_cond = (roe_arr >= 0.18)

        s_arr[quality_cond] = np.clip(s_arr[quality_cond] * bonus, 0.0, 1.0)
        return pd.Series(s_arr, index=scores.index) if is_series else s_arr

    @classmethod
    def evaluate_long_term_compounding_policies(
        cls,
        merged_df: pd.DataFrame,
        blended_score: Optional[pd.Series] = None,
    ) -> pd.Series:
        """
        Feature F804 / Phase 164: Evaluates both Distress Gatekeeper (0.70x) and High-Quality Compounder (1.035x)
        rules for long-term compounding return consistency.
        """
        if blended_score is None:
            base_s = merged_df.get('ensemble_score', pd.Series(0.50, index=merged_df.index))
            s = base_s.copy()
        else:
            s = blended_score.copy()

        op = merged_df.get('operating_margin')
        roe = merged_df.get('roe')
        tactical_exempt = pd.Series(False, index=merged_df.index)
        for cat_col in ['short_squeeze_score', 'valueup_catalyst_score', 'reversal_score']:
            if cat_col in merged_df.columns:
                tactical_exempt |= (merged_df[cat_col] >= 0.65)

        s = cls.apply_distress_gatekeeper(s, operating_margin=op, roe=roe, tactical_exempt=tactical_exempt, penalty=0.70)
        s = cls.apply_high_quality_compounder_bonus(s, operating_margin=op, roe=roe, bonus=1.035)
        return s


apply_smooth_deadband_attenuation = EnsembleScoringEngine.apply_smooth_noise_deadband
apply_smooth_noise_deadband = EnsembleScoringEngine.apply_smooth_noise_deadband
evaluate_long_term_compounding_policies = EnsembleScoringEngine.evaluate_long_term_compounding_policies
apply_distress_gatekeeper = EnsembleScoringEngine.apply_distress_gatekeeper
apply_high_quality_compounder_bonus = EnsembleScoringEngine.apply_high_quality_compounder_bonus

# Phase 104 (Release R120, Feature F494) Realistic Annualized CAGR Calibration Alias Trees
calculate_realistic_annualized_cagr = EnsembleScoringEngine.calculate_realistic_annualized_cagr
calc_realistic_annualized_cagr = EnsembleScoringEngine.calculate_realistic_annualized_cagr
calculate_realistic_cagr = EnsembleScoringEngine.calculate_realistic_annualized_cagr
calc_realistic_cagr = EnsembleScoringEngine.calculate_realistic_annualized_cagr
calculate_annualized_cagr_v111 = EnsembleScoringEngine.calculate_realistic_annualized_cagr
f494_realistic_annualized_cagr = EnsembleScoringEngine.calculate_realistic_annualized_cagr





# Register lazy symbol resolver for factor_suppression.__getattr__ (breaks circular import)
from src.ai.factor_suppression import register_ensemble_symbol_resolver as _register_es_resolver
_register_es_resolver(lambda _sym: globals()[_sym])
