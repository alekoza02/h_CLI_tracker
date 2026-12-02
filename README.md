# CLI based plotting system. 
### No external modules required (Python 3.10+).

Will be made to plot data from files, and perform ETA for processes.

---

> `__work_function.py` is an optional test-data generator that overwrites `./data.txt`; its `mode5` needs `numpy`.

### Launch
```bash
python cli_tracker.py -f \path\to\file
```

### Additional flags
- `-t` ---> typology:
    - **Default**: `seconds`
    - **Accepted**: `seconds`, `elements`
    - **Description**: type of elements to track when setting the width of the interpolation plot sliding window.
- `-n` ---> N of elements
    - **Default**: `30`
    - **Accepted**: any positive integer
    - **Description**: amount of elements to track after which the element is not shown anymore and not considered in further ETA calculations.
- `-i` ---> Show interpolation
    - **Default**: `y`
    - **Accepted**: `y`, `n`
    - **Description**: Decides to show or not the interpolation plot. Not computing the plot can result in higher performances.
- `-u` ---> min update interval 
    - **Default**: `0.5`
    - **Accepted**: any positive float
    - **Description**: Minimum time between redraws, in seconds (so the max update rate is 1/u per second). Any positive float.