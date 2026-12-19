"""CPython verdicts for samples where PyPy disagrees.

Verified with matching CPython and PyPy language versions 3.9.19, 3.10.16
and 3.11.17. Keep testing the checker even when PyPy disagrees.
"""

import sys
from pathlib import Path

PYPY_ISSUES = Path(__file__).resolve().parents[1] / "pypy_issues"


def sample_directory(kind: str) -> Path:
    """Keep unverified PyPy findings out of the regression suite."""
    root = Path(__file__).parent
    if sys.implementation.name == "pypy":
        root = PYPY_ISSUES / sys.version.split()[0]
    return root / f"{kind}_samples"


# Sample id -> (affected Python minors, expected CPython validity).
_REFERENCE: dict[str, tuple[tuple[int, ...], bool]] = {
    # __debug__ targets and class pattern keywords
    "11ebe4e9894e89d3e1ff980943b5f8359370f0781cbafc75343080c20c38fef0": (
        (10, 11),
        False,
    ),
    "234aad704bcde01d4de14e66a8a49b8f81bd41aa4ea70ec287a2826a6f3b0aab": ((9,), True),
    "27350e4b114a78bd3d8ca6017d5f6d8abf76d64a59266f830aecf29be307a524": (
        (9, 10, 11),
        True,
    ),
    "4abd3f3e505fc8fd9b454d2a1d2b6916496d7ff6af230e2a2c962c6091bfdf59": (
        (10, 11),
        False,
    ),
    "7e91e74978385f5be541a1c51911761089c14864f2cf4309fc09ad5ab14f1f4b": (
        (9, 10, 11),
        True,
    ),
    "8b1f931ffbc2356ae1ef230d9f3e1264271a6c7f2fb4aab9663ad69919b09dda": (
        (9, 10, 11),
        True,
    ),
    "9956943d9fa603050b45b80a4e7dd4d76d7f9c5d7f82e321d6cfedc3dc9fb0a8": ((9,), True),
    # Mapping literals and **rest captures
    "1c0d8443ab4b746f916dc2204009d3fa3ee922d9146039cf598f875ed3e34c5f": (
        (10, 11),
        False,
    ),
    "2155602af1015ea316d9d880bd3a6a10d0a16fecd63872a09e9661c1d8e3bd68": (
        (10, 11),
        True,
    ),
    "49fd8e7534623e7d236a5509bca8aed74ec50dd4b3e2bff8cdb780939aea194f": (
        (10, 11),
        True,
    ),
    "55a73b1a420ea994f0d528f3b1d95eac94a000284bbe9460585a5ec7c2ffe0e9": (
        (10, 11),
        True,
    ),
    "67ff7b5b3d0b212878e2ac602e602be5f36a8b34ccc6e937190346e89757c2ff": (
        (10, 11),
        False,
    ),
    "88dece9ac624eea19e795923387dea611de6bd9c016de1b76e9905ba08b96706": (
        (10, 11),
        True,
    ),
    "9ebc762310e8a5659c5e424032eb2ea922322331639939bf9f47bb6d71927f39": (
        (10, 11),
        False,
    ),
    "c6fdede9a97f3ba3b16754724b3c2b13cef811294aebcf2d20a3ce0a4ece79ca": (
        (10, 11),
        True,
    ),
    # Imports, global/nonlocal declarations and handler order
    "3dd8209c3da46de219b491e8cfe84d29edabb5d1f2b65bc453d3627a5a25dd45": (
        (9, 10, 11),
        True,
    ),
    "5837a5ef52377e61435955b745abd1e98390b33e0ec10dbea320bb78d8fc0c31": ((11,), False),
    "a40039ab3f4c9cfef8d49814c9cbe77797829a33939637b8e162259fcd6f43a5": (
        (9, 10, 11),
        True,
    ),
    "c2c5e5eb8c0020021b30e788a11b8eb132c7e8ba74a9b4a478af038589e29bea": (
        (9, 10, 11),
        True,
    ),
    "d3d0cc7ed7d0db7f64af47e597e517b20902a76d9de1ae9f834e6086aa3a8f53": (
        (9, 10, 11),
        False,
    ),
    "dfee11f1227def3b03690e430db5c6c3e3a9f2be280875fa028ab948b9b12a8a": (
        (9, 10, 11),
        True,
    ),
    "ef6ec834f631f90e58c62d0b2fe3e26f8736e57f8e89b7e93bcec78b67455792": (
        (9, 10, 11),
        True,
    ),
    "fa529b25730df722e5304bb459a8d56b5b157a207897b3ba6162376ba83a2135": (
        (9, 10, 11),
        True,
    ),
    # Private walrus names and starred comprehension iterables
    "3a0178c10bb6be802b6e79fac05e0ff2fa6866b9ed756024a226cd9c056bdd70": ((9, 10), True),
    "b84a681601957d04a1d13f800e5291bf1071e5b1305449e12613d84b8131f4ff": (
        (9, 10),
        False,
    ),
    "2a200b4d3176f141e131985cfeac673115c0ae16bea631f7c2291d3b6380af2b": ((9, 10), True),
    "3754cb8ea2d922ace44f543b58f4af6fe8ab2c336b6630852ba5fc6849cc62c2": (
        (10, 11),
        True,
    ),
    # Local and postponed annotations
    "af661f867748fbba051a6dc153838b541da54e61359acc6c8fb4d836b5270509": (
        (9, 10, 11),
        True,
    ),
    "1f8cbd8363e3cfd0705d612514528f680095c3e33bb7744b6209e85df028b1e6": ((9,), False),
    "28674f849594c4794f560f17722525990162f00a48a9fec68fc820775581dd65": ((11,), True),
    "4172e1268226e325214829ab20d6d6ea91e21977e4704839ffc3ecb22009ce1f": ((9,), False),
    "61edc5b1c45eeae814739dcce0767ac00374f5a5de339bdd4becb46521ee166b": ((9,), False),
    "668dc8551fc698d9b745d7734aac105c8865ec94a91d8e2a43cd2d33c22ccafe": ((9,), False),
    "7f562c5c5f209fb6df9fea994a0423af829ec160dd3266cbe4a57609c694ab98": (
        (9, 10, 11),
        True,
    ),
    "81d72746c74671f6f2543770aee55159be4e74415ba995e1b259e6b331dc0268": ((10,), False),
    "8df661ba61706091b735df5250d973b5bce21e6aebe51edcc699e9f21810ef74": (
        (10, 11),
        True,
    ),
    "9e6d121e61e218a4fa35c18860ce73ead1ec8aa70f7e989d9e93ad389b7fc9d6": ((11,), True),
    "9f31d976aba3d7dda59b5840e8c57f7e1037735880e915add24af7d3b9aedac2": ((11,), True),
    "b1ff723fdc158467e8fe21f4d733020d53be646aa48d17fc7e8e2be9b09188e6": ((9,), False),
    "b6fa679ba6e0e69aaf4b2d7708c4a59649b1fbb958a73fc07e724e6b638b85c3": ((11,), True),
    "cb3f8ab1018cbf83e7b62c49f68d0e6ab86621a35010710c01fd1bb9d20a03fc": ((11,), True),
    "cbbb803046f34b6d6676d84a08f02f2f497124e2249458836f75570b1ed0f690": (
        (9, 10),
        False,
    ),
    "d08d2124914908939958114a0860c0ec3a47a93fb86da1f814268628c99620c3": ((10,), False),
    "e15754422f7b7e2c277cdb20bd4f5c0c7526fda55872dd3d80bcd388d91777cc": ((10,), False),
    "fbcc1acb17050377b97d89a6a48de561745b8026bbf6af5807b311be1489922a": ((9,), False),
    # CPython's static block limit
    "07fe61dac6f46a177041b57ab392c09557679be0763d1708ca1d4c7e665c2a28": (
        (9, 10, 11),
        False,
    ),
    "144ba74fba12bf7af4521d3b52f695d0255fa8b70f8375b070ff90a7f13a5008": (
        (9, 10, 11),
        False,
    ),
    "1cfcd5da02d4f6ad20899b66016f040a833e5ca014f4cb09a1b0992888d06a2a": (
        (10, 11),
        False,
    ),
    "29de4fcb6ac7aa2619ea87e76ace8a945da0f55f876b5fbc2bb9f47fd0617450": (
        (9, 10, 11),
        False,
    ),
    "3c6f0b955abe786d83e81a4b01d45207780f52cb9d41feff0ce85088a38aa632": ((11,), False),
    "3d8d7c1eb7252892e05a20336b42f407925a596f8e75805d3a67ed2086253a01": (
        (9, 10, 11),
        False,
    ),
    "44511165b0dec6b890d10c019c457c6b66cd51fdc07e3ba494fc55a811fef130": (
        (10, 11),
        False,
    ),
    "4893137c65bd59779e7abbd5b6634219507ba900e4255283cfd7e42758f69d83": (
        (9, 10, 11),
        False,
    ),
    "4c49227c5e15fa015967fa4baade7d1f00703fdd3a3c2bff0c2c1449c21d0519": (
        (9, 10, 11),
        False,
    ),
    "4eba3a3b7a6d2baf9e6efdde438461164772fec498f9f943ce46ed4bb6bb9f2b": (
        (9, 10, 11),
        False,
    ),
    "7730d229fee019518a8c400193584d97448cb9b0a33f59ad756340bee5cc2079": (
        (9, 10, 11),
        False,
    ),
    "7bac8bafd0cb3caadeddc83e89b7397c09ce9dfd24839ca388ef0acdb7ba0bc9": (
        (9, 10, 11),
        False,
    ),
    "835dffb6a8f474bd325545d4cfabb31a62ab7a284ed004282c60539674591564": (
        (9, 10, 11),
        False,
    ),
    "8b2c2e00f2cc15587746ce0bb5bac60f8568b74e60d9481950cc4ddb9bef242f": (
        (9, 10, 11),
        False,
    ),
    "98574f63a8cba2e6a411553f014a8656eca7f9c94cf95560bd324d369f364e45": (
        (9, 10, 11),
        False,
    ),
    "a36d9053a1363a0df6031d77fd59ab5575b26f82a9632ec7e0f5ab03c53b8893": (
        (9, 10, 11),
        False,
    ),
    "b0848237abf8ca07585e14b768fe915acd2ac73829874acb8eb785721ec42ee7": (
        (9, 10, 11),
        False,
    ),
    "b297b3684b9c59ced9e365f0b3a58e45249c36c679e2595745657f90bd84681a": ((11,), False),
    "b4034b572e5c90733e9c49ac1d4c356c223c74601a032ff72443dd4badfa97dc": (
        (9, 10, 11),
        False,
    ),
    "b8a4cea6d8c8e9068a18cfc8b79324c436b859e00ca07e3e5150feaf9cb9f2f6": (
        (9, 10, 11),
        False,
    ),
    "bece639c47155b0145bd6a2290bbf70789e2d10711658f6cf99b0ceb8ef93817": (
        (9, 10, 11),
        False,
    ),
    "bf1f6f7ded3f0bf7cc4836158c780c516d4f74c64a8143f92807f7773f931020": (
        (9, 10, 11),
        False,
    ),
    "dc9675dcf06eb2fdade6fd2ebeaa267f013ce05bb6155caa77cd1de53b48df86": (
        (9, 10, 11),
        False,
    ),
    "df1801c52fb8a74712465be2f88f47c6b6ddfc48be33ab1285df461570ebe437": (
        (9, 10, 11),
        False,
    ),
}


def cpython_verdict(sample: str, observed: bool) -> bool:
    versions, expected = _REFERENCE.get(sample, ((), observed))
    return expected if sys.version_info.minor in versions else observed
