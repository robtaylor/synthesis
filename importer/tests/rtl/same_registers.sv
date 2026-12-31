// Registers that are copies of others, or constant, and some that only look like it.
module same_registers (
    input logic clk_i,
    input logic rst_ni,
    input logic en_i,
    input logic other_en_i,
    input logic [3:0] a_i,
    input logic [3:0] b_i,
    output logic [3:0] plain_o,
    output logic [3:0] chain_o,
    output logic [3:0] held_o,
    output logic [3:0] differ_o,
    output logic [3:0] fixed_o,
    output logic [3:0] count_o,
    output logic [3:0] mixed_o
);
    // The same input twice, and then a second stage that's only the same because the first one is.
    logic [3:0] first, first_copy, second, second_copy;
    always_ff @(posedge clk_i or negedge rst_ni)
        if (!rst_ni) begin
            first <= '0;
            first_copy <= '0;
            second <= '0;
            second_copy <= '0;
        end else begin
            first <= a_i & b_i;
            first_copy <= b_i & a_i;
            second <= first + 4'd3;
            second_copy <= first_copy + 4'd3;
        end
    assign plain_o = first ^ {first_copy[0], first_copy[3:1]};
    assign chain_o = second & {second_copy[1:0], second_copy[3:2]};

    // Without a reset, with an enable. The third one has another enable.
    logic [3:0] held, held_copy, held_other;
    always_ff @(posedge clk_i) begin
        if (en_i) held <= a_i;
        if (en_i) held_copy <= a_i;
        if (other_en_i) held_other <= a_i;
    end
    assign held_o = held ^ {held_copy[2:0], held_copy[3]} ^ held_other;

    // The same input, but another reset value or edge.
    logic [3:0] low, high, falling;
    always_ff @(posedge clk_i or negedge rst_ni)
        if (!rst_ni) begin
            low <= '0;
            high <= '1;
        end else begin
            low <= b_i;
            high <= b_i;
        end
    always_ff @(negedge clk_i or negedge rst_ni)
        if (!rst_ni) falling <= '0;
        else falling <= b_i;
    assign differ_o = (low + high) ^ falling;

    // Only ever loads one constant, and has no reset.
    logic [3:0] fixed;
    always_ff @(posedge clk_i) if (en_i) fixed <= 4'b0110;
    assign fixed_o = fixed ^ a_i;

    // The first never loads anything, so it can be 0 for good, and then the second has to follow its input. The third
    // can only be unknown or 1.
    logic [3:0] never, sticky, sticky_too;
    always_ff @(posedge clk_i) begin
        if (en_i && !en_i) never <= a_i;
        sticky <= never | b_i;
        sticky_too <= sticky_too | (a_i & {4{en_i}});
    end
    assign mixed_o = sticky ^ sticky_too;

    // Two counters that go together, and one bit that starts out different.
    logic [3:0] count, count_copy;
    logic flip, flip_late;
    always_ff @(posedge clk_i or negedge rst_ni)
        if (!rst_ni) begin
            count <= '0;
            count_copy <= '0;
            flip <= '0;
            flip_late <= '1;
        end else begin
            if (en_i) count <= count + 4'd1;
            if (en_i) count_copy <= count_copy + 4'd1;
            flip <= !flip;
            flip_late <= !flip_late;
        end
    assign count_o = (count ^ {count_copy[0], count_copy[3:1]}) + {2'b0, flip, flip_late};
endmodule
