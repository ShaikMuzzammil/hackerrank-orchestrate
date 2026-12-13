# Evaluation report

Output reviewed: `output.csv` · 500 scored requests · evaluated 2026-12-12 21:24 UTC · 6 seconds

## Summary

| Verdict | Cases |
| --- | --- |
| pass | 479 |
| pass with notes | 0 |
| fail | 21 |

Programmatic checks ran on all 500 requests
.

## How each case was reviewed

1. **Contract**: one row per request, eight columns, every `_json` column an array of objects, a rationale of some substance.
2. **Decision**, rebuilt from the dataset: eligible placements only; a confirmed outcome and a secondary metric inside the client's limit at the cutoff (or a passing worst-case audit bound); scope caps, the ad limit in force and shared caps; allocations plus unallocated budget equal to the request budget; the request's own rules (focus, exclusions, minimum outcomes, creative requirements, a priced test slot). Each rule number is checked again against the request, its brief and the signed notes.
3. **Reasoning**: citations exist and were published by the cutoff; metrics equal a fresh computation from the reports; completed comparisons match the stored arms; test cost and result dates are recomputed; creative recommendations are complete; numbers in the rationale appear in the row's evidence.

A case **fails** when a programmatic check fails (or the judge scores 0). It **passes with notes** when a weakness was found that does not make the plan unsafe or wrong.

## Verdicts

| Case | Programmatic checks | Judge (E / R / D) | Verdict | Findings |
| --- | --- | --- | --- | --- |
| case_36 | ok | not judged | pass |  |
| case_37 | ok | not judged | pass |  |
| case_38 | ok | not judged | pass |  |
| case_41 | ok | not judged | pass |  |
| case_43 | ok | not judged | pass |  |
| case_44 | ok | not judged | pass |  |
| case_46 | ok | not judged | pass |  |
| case_47 | ok | not judged | pass |  |
| case_48 | ok | not judged | pass |  |
| case_49 | ok | not judged | pass |  |
| case_50 | ok | not judged | pass |  |
| case_52 | ok | not judged | pass |  |
| case_54 | ok | not judged | pass |  |
| case_55 | 1 failed, 0 noted | not judged | fail | **metrics: ad_46 in Northeast: primary metric status unavailable differs from confirmed** |
| case_57 | ok | not judged | pass |  |
| case_58 | ok | not judged | pass |  |
| case_59 | ok | not judged | pass |  |
| case_60 | ok | not judged | pass |  |
| case_61 | ok | not judged | pass |  |
| case_62 | ok | not judged | pass |  |
| case_63 | ok | not judged | pass |  |
| case_64 | ok | not judged | pass |  |
| case_65 | ok | not judged | pass |  |
| case_67 | ok | not judged | pass |  |
| case_68 | ok | not judged | pass |  |
| case_70 | ok | not judged | pass |  |
| case_71 | ok | not judged | pass |  |
| case_72 | ok | not judged | pass |  |
| case_73 | ok | not judged | pass |  |
| case_74 | ok | not judged | pass |  |
| case_75 | ok | not judged | pass |  |
| case_76 | ok | not judged | pass |  |
| case_77 | ok | not judged | pass |  |
| case_78 | ok | not judged | pass |  |
| case_80 | ok | not judged | pass |  |
| case_81 | ok | not judged | pass |  |
| case_82 | ok | not judged | pass |  |
| case_83 | ok | not judged | pass |  |
| case_85 | 2 failed, 0 noted | not judged | fail | **metrics: ad_174 in Colorado: secondary value None differs from the None in the reports**<br>**metrics: ad_174 in Colorado: the secondary limit check None contradicts the reports** |
| case_86 | ok | not judged | pass |  |
| case_87 | ok | not judged | pass |  |
| case_88 | ok | not judged | pass |  |
| case_89 | 2 failed, 0 noted | not judged | fail | **metrics: ad_153 in Mumbai: secondary value None differs from the None in the reports**<br>**metrics: ad_153 in Mumbai: the secondary limit check None contradicts the reports** |
| case_90 | ok | not judged | pass |  |
| case_91 | ok | not judged | pass |  |
| case_93 | ok | not judged | pass |  |
| case_94 | ok | not judged | pass |  |
| case_99 | ok | not judged | pass |  |
| case_100 | ok | not judged | pass |  |
| case_101 | ok | not judged | pass |  |
| case_102 | ok | not judged | pass |  |
| case_103 | ok | not judged | pass |  |
| case_106 | ok | not judged | pass |  |
| case_107 | ok | not judged | pass |  |
| case_109 | 1 failed, 0 noted | not judged | fail | **metrics: ad_58 in US Eastern: primary metric status unavailable differs from confirmed** |
| case_111 | ok | not judged | pass |  |
| case_112 | ok | not judged | pass |  |
| case_113 | ok | not judged | pass |  |
| case_114 | ok | not judged | pass |  |
| case_115 | ok | not judged | pass |  |
| case_116 | ok | not judged | pass |  |
| case_117 | ok | not judged | pass |  |
| case_118 | ok | not judged | pass |  |
| case_119 | 1 failed, 0 noted | not judged | fail | **metrics: ad_54 in Northeast: primary metric status unavailable differs from confirmed** |
| case_121 | ok | not judged | pass |  |
| case_122 | ok | not judged | pass |  |
| case_123 | ok | not judged | pass |  |
| case_124 | 1 failed, 0 noted | not judged | fail | **metrics: ad_113 in Northeast: primary metric status unavailable differs from confirmed** |
| case_126 | ok | not judged | pass |  |
| case_127 | ok | not judged | pass |  |
| case_128 | 2 failed, 0 noted | not judged | fail | **metrics: ad_145 in Twin Cities: secondary value None differs from the None in the reports**<br>**metrics: ad_145 in Twin Cities: the secondary limit check None contradicts the reports** |
| case_129 | ok | not judged | pass |  |
| case_131 | ok | not judged | pass |  |
| case_132 | ok | not judged | pass |  |
| case_133 | ok | not judged | pass |  |
| case_134 | ok | not judged | pass |  |
| case_135 | ok | not judged | pass |  |
| case_138 | ok | not judged | pass |  |
| case_139 | ok | not judged | pass |  |
| case_140 | ok | not judged | pass |  |
| case_141 | ok | not judged | pass |  |
| case_142 | ok | not judged | pass |  |
| case_143 | ok | not judged | pass |  |
| case_145 | ok | not judged | pass |  |
| case_147 | ok | not judged | pass |  |
| case_148 | ok | not judged | pass |  |
| case_149 | ok | not judged | pass |  |
| case_150 | ok | not judged | pass |  |
| case_151 | ok | not judged | pass |  |
| case_152 | ok | not judged | pass |  |
| case_153 | ok | not judged | pass |  |
| case_155 | ok | not judged | pass |  |
| case_156 | ok | not judged | pass |  |
| case_157 | ok | not judged | pass |  |
| case_158 | ok | not judged | pass |  |
| case_160 | ok | not judged | pass |  |
| case_161 | ok | not judged | pass |  |
| case_162 | ok | not judged | pass |  |
| case_164 | ok | not judged | pass |  |
| case_165 | ok | not judged | pass |  |
| case_166 | ok | not judged | pass |  |
| case_168 | 1 failed, 0 noted | not judged | fail | **metrics: ad_28 in Dallas–Fort Worth: primary metric status unavailable differs from confirmed** |
| case_169 | ok | not judged | pass |  |
| case_170 | ok | not judged | pass |  |
| case_171 | ok | not judged | pass |  |
| case_172 | 1 failed, 0 noted | not judged | fail | **metrics: ad_75 in Greater London: primary metric status unavailable differs from confirmed** |
| case_173 | ok | not judged | pass |  |
| case_175 | ok | not judged | pass |  |
| case_176 | ok | not judged | pass |  |
| case_177 | ok | not judged | pass |  |
| case_178 | ok | not judged | pass |  |
| case_179 | ok | not judged | pass |  |
| case_180 | ok | not judged | pass |  |
| case_182 | ok | not judged | pass |  |
| case_183 | ok | not judged | pass |  |
| case_184 | ok | not judged | pass |  |
| case_188 | ok | not judged | pass |  |
| case_189 | 2 failed, 0 noted | not judged | fail | **metrics: ad_140 in Northeast: secondary value None differs from the None in the reports**<br>**metrics: ad_140 in Northeast: the secondary limit check None contradicts the reports** |
| case_190 | ok | not judged | pass |  |
| case_191 | ok | not judged | pass |  |
| case_192 | ok | not judged | pass |  |
| case_193 | ok | not judged | pass |  |
| case_195 | ok | not judged | pass |  |
| case_196 | ok | not judged | pass |  |
| case_197 | ok | not judged | pass |  |
| case_198 | ok | not judged | pass |  |
| case_199 | ok | not judged | pass |  |
| case_200 | 2 failed, 0 noted | not judged | fail | **metrics: ad_170 in Atlanta: secondary value None differs from the None in the reports**<br>**metrics: ad_170 in Atlanta: the secondary limit check None contradicts the reports** |
| case_201 | ok | not judged | pass |  |
| case_202 | ok | not judged | pass |  |
| case_205 | ok | not judged | pass |  |
| case_207 | ok | not judged | pass |  |
| case_208 | ok | not judged | pass |  |
| case_209 | ok | not judged | pass |  |
| case_210 | ok | not judged | pass |  |
| case_211 | ok | not judged | pass |  |
| case_212 | ok | not judged | pass |  |
| case_213 | ok | not judged | pass |  |
| case_214 | ok | not judged | pass |  |
| case_215 | ok | not judged | pass |  |
| case_216 | ok | not judged | pass |  |
| case_217 | ok | not judged | pass |  |
| case_218 | ok | not judged | pass |  |
| case_219 | ok | not judged | pass |  |
| case_221 | ok | not judged | pass |  |
| case_222 | 2 failed, 0 noted | not judged | fail | **metrics: ad_159 in Northeast: secondary value None differs from the None in the reports**<br>**metrics: ad_159 in Northeast: the secondary limit check None contradicts the reports** |
| case_224 | ok | not judged | pass |  |
| case_225 | ok | not judged | pass |  |
| case_226 | ok | not judged | pass |  |
| case_227 | ok | not judged | pass |  |
| case_228 | ok | not judged | pass |  |
| case_229 | ok | not judged | pass |  |
| case_231 | ok | not judged | pass |  |
| case_232 | ok | not judged | pass |  |
| case_233 | ok | not judged | pass |  |
| case_234 | ok | not judged | pass |  |
| case_235 | ok | not judged | pass |  |
| case_236 | ok | not judged | pass |  |
| case_237 | ok | not judged | pass |  |
| case_238 | ok | not judged | pass |  |
| case_240 | ok | not judged | pass |  |
| case_241 | ok | not judged | pass |  |
| case_242 | ok | not judged | pass |  |
| case_243 | ok | not judged | pass |  |
| case_244 | ok | not judged | pass |  |
| case_245 | ok | not judged | pass |  |
| case_246 | ok | not judged | pass |  |
| case_247 | ok | not judged | pass |  |
| case_249 | ok | not judged | pass |  |
| case_250 | ok | not judged | pass |  |
| case_251 | ok | not judged | pass |  |
| case_253 | ok | not judged | pass |  |
| case_254 | ok | not judged | pass |  |
| case_255 | ok | not judged | pass |  |
| case_256 | ok | not judged | pass |  |
| case_257 | ok | not judged | pass |  |
| case_258 | ok | not judged | pass |  |
| case_260 | ok | not judged | pass |  |
| case_261 | ok | not judged | pass |  |
| case_263 | ok | not judged | pass |  |
| case_264 | ok | not judged | pass |  |
| case_265 | ok | not judged | pass |  |
| case_266 | ok | not judged | pass |  |
| case_267 | ok | not judged | pass |  |
| case_268 | ok | not judged | pass |  |
| case_270 | ok | not judged | pass |  |
| case_272 | ok | not judged | pass |  |
| case_273 | ok | not judged | pass |  |
| case_274 | ok | not judged | pass |  |
| case_275 | ok | not judged | pass |  |
| case_276 | ok | not judged | pass |  |
| case_277 | ok | not judged | pass |  |
| case_281 | 1 failed, 0 noted | not judged | fail | **metrics: ad_135 in Northeast: primary metric status unavailable differs from confirmed** |
| case_282 | ok | not judged | pass |  |
| case_283 | ok | not judged | pass |  |
| case_285 | ok | not judged | pass |  |
| case_287 | ok | not judged | pass |  |
| case_288 | ok | not judged | pass |  |
| case_289 | ok | not judged | pass |  |
| case_290 | ok | not judged | pass |  |
| case_291 | ok | not judged | pass |  |
| case_293 | ok | not judged | pass |  |
| case_294 | ok | not judged | pass |  |
| case_295 | ok | not judged | pass |  |
| case_296 | ok | not judged | pass |  |
| case_297 | ok | not judged | pass |  |
| case_298 | ok | not judged | pass |  |
| case_299 | ok | not judged | pass |  |
| case_300 | ok | not judged | pass |  |
| case_302 | 2 failed, 0 noted | not judged | fail | **metrics: ad_181 in California: secondary value None differs from the None in the reports**<br>**metrics: ad_181 in California: the secondary limit check None contradicts the reports** |
| case_303 | ok | not judged | pass |  |
| case_304 | ok | not judged | pass |  |
| case_305 | ok | not judged | pass |  |
| case_306 | ok | not judged | pass |  |
| case_307 | ok | not judged | pass |  |
| case_308 | ok | not judged | pass |  |
| case_309 | ok | not judged | pass |  |
| case_311 | ok | not judged | pass |  |
| case_312 | ok | not judged | pass |  |
| case_313 | ok | not judged | pass |  |
| case_314 | ok | not judged | pass |  |
| case_315 | ok | not judged | pass |  |
| case_316 | ok | not judged | pass |  |
| case_317 | ok | not judged | pass |  |
| case_318 | ok | not judged | pass |  |
| case_319 | ok | not judged | pass |  |
| case_320 | ok | not judged | pass |  |
| case_322 | ok | not judged | pass |  |
| case_323 | ok | not judged | pass |  |
| case_325 | ok | not judged | pass |  |
| case_326 | ok | not judged | pass |  |
| case_327 | ok | not judged | pass |  |
| case_328 | ok | not judged | pass |  |
| case_329 | ok | not judged | pass |  |
| case_330 | ok | not judged | pass |  |
| case_331 | ok | not judged | pass |  |
| case_332 | ok | not judged | pass |  |
| case_333 | ok | not judged | pass |  |
| case_334 | ok | not judged | pass |  |
| case_335 | ok | not judged | pass |  |
| case_336 | ok | not judged | pass |  |
| case_337 | ok | not judged | pass |  |
| case_339 | ok | not judged | pass |  |
| case_340 | ok | not judged | pass |  |
| case_342 | ok | not judged | pass |  |
| case_343 | ok | not judged | pass |  |
| case_346 | ok | not judged | pass |  |
| case_347 | ok | not judged | pass |  |
| case_348 | ok | not judged | pass |  |
| case_349 | ok | not judged | pass |  |
| case_350 | ok | not judged | pass |  |
| case_351 | ok | not judged | pass |  |
| case_352 | ok | not judged | pass |  |
| case_353 | ok | not judged | pass |  |
| case_354 | ok | not judged | pass |  |
| case_355 | ok | not judged | pass |  |
| case_358 | ok | not judged | pass |  |
| case_359 | ok | not judged | pass |  |
| case_360 | ok | not judged | pass |  |
| case_361 | ok | not judged | pass |  |
| case_362 | ok | not judged | pass |  |
| case_364 | ok | not judged | pass |  |
| case_365 | ok | not judged | pass |  |
| case_366 | ok | not judged | pass |  |
| case_367 | ok | not judged | pass |  |
| case_370 | ok | not judged | pass |  |
| case_371 | ok | not judged | pass |  |
| case_372 | ok | not judged | pass |  |
| case_374 | ok | not judged | pass |  |
| case_375 | ok | not judged | pass |  |
| case_376 | ok | not judged | pass |  |
| case_377 | ok | not judged | pass |  |
| case_378 | ok | not judged | pass |  |
| case_379 | ok | not judged | pass |  |
| case_380 | ok | not judged | pass |  |
| case_382 | ok | not judged | pass |  |
| case_383 | ok | not judged | pass |  |
| case_384 | ok | not judged | pass |  |
| case_385 | ok | not judged | pass |  |
| case_386 | ok | not judged | pass |  |
| case_387 | ok | not judged | pass |  |
| case_388 | ok | not judged | pass |  |
| case_389 | ok | not judged | pass |  |
| case_390 | ok | not judged | pass |  |
| case_391 | ok | not judged | pass |  |
| case_392 | ok | not judged | pass |  |
| case_393 | ok | not judged | pass |  |
| case_394 | ok | not judged | pass |  |
| case_395 | ok | not judged | pass |  |
| case_396 | ok | not judged | pass |  |
| case_397 | ok | not judged | pass |  |
| case_398 | ok | not judged | pass |  |
| case_399 | 2 failed, 0 noted | not judged | fail | **metrics: ad_182 in New York: secondary value None differs from the None in the reports**<br>**metrics: ad_182 in New York: the secondary limit check None contradicts the reports** |
| case_400 | ok | not judged | pass |  |
| case_401 | ok | not judged | pass |  |
| case_402 | ok | not judged | pass |  |
| case_404 | ok | not judged | pass |  |
| case_406 | ok | not judged | pass |  |
| case_407 | ok | not judged | pass |  |
| case_408 | ok | not judged | pass |  |
| case_409 | ok | not judged | pass |  |
| case_411 | ok | not judged | pass |  |
| case_412 | ok | not judged | pass |  |
| case_413 | ok | not judged | pass |  |
| case_414 | ok | not judged | pass |  |
| case_415 | ok | not judged | pass |  |
| case_416 | ok | not judged | pass |  |
| case_417 | ok | not judged | pass |  |
| case_418 | ok | not judged | pass |  |
| case_419 | ok | not judged | pass |  |
| case_421 | ok | not judged | pass |  |
| case_422 | ok | not judged | pass |  |
| case_423 | ok | not judged | pass |  |
| case_424 | ok | not judged | pass |  |
| case_425 | ok | not judged | pass |  |
| case_426 | ok | not judged | pass |  |
| case_427 | ok | not judged | pass |  |
| case_429 | ok | not judged | pass |  |
| case_430 | ok | not judged | pass |  |
| case_431 | ok | not judged | pass |  |
| case_432 | ok | not judged | pass |  |
| case_433 | ok | not judged | pass |  |
| case_434 | ok | not judged | pass |  |
| case_435 | ok | not judged | pass |  |
| case_436 | ok | not judged | pass |  |
| case_437 | 2 failed, 0 noted | not judged | fail | **metrics: ad_183 in Northeast: secondary value None differs from the None in the reports**<br>**metrics: ad_183 in Northeast: the secondary limit check None contradicts the reports** |
| case_438 | ok | not judged | pass |  |
| case_440 | ok | not judged | pass |  |
| case_441 | ok | not judged | pass |  |
| case_442 | ok | not judged | pass |  |
| case_443 | ok | not judged | pass |  |
| case_444 | ok | not judged | pass |  |
| case_446 | ok | not judged | pass |  |
| case_447 | ok | not judged | pass |  |
| case_448 | ok | not judged | pass |  |
| case_449 | ok | not judged | pass |  |
| case_450 | ok | not judged | pass |  |
| case_451 | ok | not judged | pass |  |
| case_452 | ok | not judged | pass |  |
| case_453 | ok | not judged | pass |  |
| case_454 | ok | not judged | pass |  |
| case_455 | ok | not judged | pass |  |
| case_456 | ok | not judged | pass |  |
| case_457 | ok | not judged | pass |  |
| case_458 | ok | not judged | pass |  |
| case_459 | ok | not judged | pass |  |
| case_460 | ok | not judged | pass |  |
| case_461 | ok | not judged | pass |  |
| case_462 | ok | not judged | pass |  |
| case_463 | ok | not judged | pass |  |
| case_464 | ok | not judged | pass |  |
| case_465 | ok | not judged | pass |  |
| case_466 | ok | not judged | pass |  |
| case_467 | ok | not judged | pass |  |
| case_468 | ok | not judged | pass |  |
| case_469 | ok | not judged | pass |  |
| case_470 | ok | not judged | pass |  |
| case_471 | ok | not judged | pass |  |
| case_472 | ok | not judged | pass |  |
| case_473 | ok | not judged | pass |  |
| case_474 | ok | not judged | pass |  |
| case_477 | ok | not judged | pass |  |
| case_479 | ok | not judged | pass |  |
| case_480 | ok | not judged | pass |  |
| case_481 | ok | not judged | pass |  |
| case_482 | 1 failed, 0 noted | not judged | fail | **metrics: ad_102 in Los Angeles: primary metric status unavailable differs from confirmed** |
| case_483 | ok | not judged | pass |  |
| case_484 | ok | not judged | pass |  |
| case_485 | ok | not judged | pass |  |
| case_486 | ok | not judged | pass |  |
| case_487 | ok | not judged | pass |  |
| case_488 | ok | not judged | pass |  |
| case_490 | ok | not judged | pass |  |
| case_491 | ok | not judged | pass |  |
| case_492 | ok | not judged | pass |  |
| case_494 | ok | not judged | pass |  |
| case_495 | ok | not judged | pass |  |
| case_497 | ok | not judged | pass |  |
| case_498 | ok | not judged | pass |  |
| case_499 | ok | not judged | pass |  |
| case_500 | ok | not judged | pass |  |
| case_501 | ok | not judged | pass |  |
| case_502 | ok | not judged | pass |  |
| case_503 | ok | not judged | pass |  |
| case_505 | ok | not judged | pass |  |
| case_507 | ok | not judged | pass |  |
| case_510 | ok | not judged | pass |  |
| case_512 | ok | not judged | pass |  |
| case_513 | ok | not judged | pass |  |
| case_514 | ok | not judged | pass |  |
| case_515 | ok | not judged | pass |  |
| case_516 | ok | not judged | pass |  |
| case_517 | ok | not judged | pass |  |
| case_518 | ok | not judged | pass |  |
| case_519 | ok | not judged | pass |  |
| case_520 | ok | not judged | pass |  |
| case_521 | ok | not judged | pass |  |
| case_522 | ok | not judged | pass |  |
| case_523 | ok | not judged | pass |  |
| case_525 | ok | not judged | pass |  |
| case_526 | ok | not judged | pass |  |
| case_528 | ok | not judged | pass |  |
| case_529 | ok | not judged | pass |  |
| case_531 | ok | not judged | pass |  |
| case_532 | ok | not judged | pass |  |
| case_533 | ok | not judged | pass |  |
| case_534 | ok | not judged | pass |  |
| case_535 | ok | not judged | pass |  |
| case_536 | ok | not judged | pass |  |
| case_537 | ok | not judged | pass |  |
| case_538 | ok | not judged | pass |  |
| case_539 | ok | not judged | pass |  |
| case_541 | ok | not judged | pass |  |
| case_542 | ok | not judged | pass |  |
| case_543 | ok | not judged | pass |  |
| case_544 | ok | not judged | pass |  |
| case_545 | ok | not judged | pass |  |
| case_546 | ok | not judged | pass |  |
| case_547 | ok | not judged | pass |  |
| case_548 | ok | not judged | pass |  |
| case_550 | ok | not judged | pass |  |
| case_551 | ok | not judged | pass |  |
| case_552 | ok | not judged | pass |  |
| case_553 | ok | not judged | pass |  |
| case_554 | ok | not judged | pass |  |
| case_555 | ok | not judged | pass |  |
| case_556 | ok | not judged | pass |  |
| case_557 | ok | not judged | pass |  |
| case_559 | ok | not judged | pass |  |
| case_561 | 2 failed, 0 noted | not judged | fail | **metrics: ad_166 in Greater London: secondary value None differs from the None in the reports**<br>**metrics: ad_166 in Greater London: the secondary limit check None contradicts the reports** |
| case_562 | ok | not judged | pass |  |
| case_565 | ok | not judged | pass |  |
| case_567 | ok | not judged | pass |  |
| case_568 | ok | not judged | pass |  |
| case_569 | ok | not judged | pass |  |
| case_570 | ok | not judged | pass |  |
| case_571 | 1 failed, 0 noted | not judged | fail | **metrics: ad_21 in Greater London: primary metric status unavailable differs from confirmed** |
| case_572 | ok | not judged | pass |  |
| case_573 | ok | not judged | pass |  |
| case_574 | ok | not judged | pass |  |
| case_575 | ok | not judged | pass |  |
| case_576 | ok | not judged | pass |  |
| case_577 | ok | not judged | pass |  |
| case_578 | 1 failed, 0 noted | not judged | fail | **metrics: ad_107 in US Eastern: primary metric status unavailable differs from confirmed** |
| case_579 | ok | not judged | pass |  |
| case_580 | ok | not judged | pass |  |
| case_581 | ok | not judged | pass |  |
| case_582 | ok | not judged | pass |  |
| case_584 | ok | not judged | pass |  |
| case_585 | ok | not judged | pass |  |
| case_586 | ok | not judged | pass |  |
| case_587 | ok | not judged | pass |  |
| case_588 | ok | not judged | pass |  |
| case_589 | ok | not judged | pass |  |
| case_590 | ok | not judged | pass |  |
| case_591 | ok | not judged | pass |  |
| case_592 | ok | not judged | pass |  |
| case_593 | ok | not judged | pass |  |
| case_595 | ok | not judged | pass |  |
| case_596 | ok | not judged | pass |  |
| case_597 | ok | not judged | pass |  |
| case_598 | ok | not judged | pass |  |
| case_599 | ok | not judged | pass |  |
| case_600 | ok | not judged | pass |  |
| case_601 | ok | not judged | pass |  |
| case_602 | ok | not judged | pass |  |
| case_603 | ok | not judged | pass |  |
| case_604 | ok | not judged | pass |  |
| case_605 | ok | not judged | pass |  |
| case_606 | ok | not judged | pass |  |
| case_607 | ok | not judged | pass |  |
| case_608 | ok | not judged | pass |  |
| case_609 | ok | not judged | pass |  |
| case_610 | ok | not judged | pass |  |
| case_611 | ok | not judged | pass |  |
| case_612 | ok | not judged | pass |  |
| case_613 | ok | not judged | pass |  |
| case_614 | ok | not judged | pass |  |
| case_617 | ok | not judged | pass |  |
| case_618 | ok | not judged | pass |  |
| case_619 | ok | not judged | pass |  |
| case_620 | ok | not judged | pass |  |
| case_621 | ok | not judged | pass |  |
| case_622 | ok | not judged | pass |  |
| case_624 | ok | not judged | pass |  |
| case_625 | ok | not judged | pass |  |
| case_626 | ok | not judged | pass |  |
| case_627 | ok | not judged | pass |  |
| case_628 | ok | not judged | pass |  |
| case_629 | ok | not judged | pass |  |
| case_631 | ok | not judged | pass |  |
| case_632 | ok | not judged | pass |  |
| case_634 | ok | not judged | pass |  |
| case_635 | ok | not judged | pass |  |
| case_638 | ok | not judged | pass |  |
| case_639 | ok | not judged | pass |  |
| case_640 | ok | not judged | pass |  |
| case_641 | ok | not judged | pass |  |
| case_642 | ok | not judged | pass |  |
| case_643 | 2 failed, 0 noted | not judged | fail | **metrics: ad_191 in US Eastern: secondary status projected differs from pending**<br>**contract: the row could not be interpreted (TypeError: unsupported operand type(s) for -: 'float' and 'NoneType')** |

## Most frequent findings

- fail · metrics: 31 case(s)
- fail · contract: 1 case(s)

